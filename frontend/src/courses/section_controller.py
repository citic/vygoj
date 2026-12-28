""" Sections (groups) of courses: the form where a professor offers a prepared course in a new
section, the page of a section for its professor, with the progress of its students, its form, and
the form of its assessment scheme and of its nested schemes (courses/assessment_form.py), or of
another scheme with a name, which the section may use instead, the update of a section to the last
version of its course, and the enrollment of users in the open sections
(courses/course_section.py) """

import datetime

import flask
import flask_wtf
import wtforms
from flask import current_app as app
from flask_babel import gettext, lazy_gettext, ngettext
from sqlalchemy.exc import IntegrityError
from wtforms import validators

from activity_log import log_event
from content.material_warnings import warning_text
from courses.course_section import (DURATION_WEEKS, DURATIONS, INDEFINITE, MAX_COST, MAX_NUMBER,
    MAX_WEEKS, MAX_YEAR, MAX_SECTIONS_PER_COURSE, MIN_NUMBER, MIN_WEEKS, MIN_YEAR, MODALITIES,
    NO_YEAR, SECTION_CODE_FIELDS, SECTION_FIELDS, TERMS, CourseSection, Enrollment, section_code,
    section_labels, taken_numbers)
from courses.assessment_form import (AssessmentForm, SchemeChoiceForm, SchemeFieldsets,
    assessment_form, choosable_roots, choose_scheme, tree_values)
from courses.assessment_scheme import MAX_NAME_LENGTH, AssessmentScheme
from courses.rubric import (Rubric, Scale, item_name_taken, remove_unused_items,
    sections_using_items)
from courses.rubric_form import rubric_key, scale_key
from courses.scheme_tree import name_taken, remove_unused, section_label, sections_using
from courses.course_controller import CourseController
from courses.course_viewer import CourseViewer
from courses.material_dates import CourseDates, date_changes
from courses.material_points import drafts_of, language_conflicts_of, problem_values
from courses.offered_section import UNIT_FIELDS
from courses.period_changes import PERIOD_FIELDS, period_changes
from courses.repo_course import RepoCourse, reported_names
from courses.section_assistant import SectionAssistant
from courses.section_average import section_average
from courses.section_calendar import form_calendar
from courses.section_progress import section_progress
from courses.section_repository import (available_courses, first_weights, last_version,
    repo_changes, repo_error, repo_label, show_repo)
from courses.section_roster import SectionRoster, has_student_work
from courses.section_unit import MAX_SECTION_UNITS
from courses.signature_sheet import SignatureForm, least_count
from db import db
from forms import CampusCodeField, IdsField, choices
from pages.page_changes import section_changes
from repos.git_repo import GitError
from units.academic_unit import MAX_CAMPUS_LENGTH, AcademicUnit, institutions
from users import MAX_PASSWORD_LENGTH, LoginAttempt, User, has_role

# Numbers of the sections that the form of a new section offers at once, with up to 3 digits and
# separated by spaces, e.g. 003 005 006, and the most of them in a form
NUMBERS_PATTERN = r'\s*[0-9]{1,3}( +[0-9]{1,3})*\s*'
MAX_NUMBERS = 20
# Fields of the form that the unit decides in a section of its offers (UNIT_FIELDS)
OFFERED_FIELDS = tuple(name for name in SECTION_FIELDS if name in UNIT_FIELDS
    and name != 'currency')
# Number of the section in the form of a section that exists
NUMBER_PATTERN = r'\s*[0-9]{1,3}\s*'
# Headers of the pages with the password of a section: the browser does not keep them in its disk
NO_STORE = { 'Cache-Control': 'no-store' }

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

def taken_name_error(name: str, ref: str) -> str | None:
    """ Return the error of a name that another scheme, rubric, or scale has, by the kind of the
    given ref of the form of the schemes of a section (but the one of the ref), or None """
    rubric_id, scale_id = rubric_key(ref), scale_key(ref)
    if rubric_id is not None:
        if item_name_taken(Rubric, name, rubric_id if isinstance(rubric_id, int) else None):
            return gettext('Another rubric has this name.')
    elif scale_id is not None:
        if item_name_taken(Scale, name, scale_id if isinstance(scale_id, int) else None):
            return gettext('Another scale has this name.')
    elif name_taken(name, int(ref[1:]) if ref[:1] == 's' and ref[1:].isdigit() else None):
        return gettext('Another assessment scheme has this name.')
    return None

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
        # The names of the fields that cannot change, and whether that is because the section has
        # students, whose solutions its code names
        self.fixed = set()
        self.locked = False
        if not self.is_submitted():
            if self.year.data is None:
                self.year.data = datetime.date.today().year
            if self.weeks.data is None:
                self.weeks.data = DURATION_WEEKS.get(self.duration.data)

    def is_submitted(self) -> bool:
        """ Return whether this form was sent, not the form of the assessment scheme """
        return self.bound and super().is_submitted()

    def edit_one(self, locked: bool, offered: bool = False):
        """ Make the form edit a section that exists, with one number. If it is locked (the
        section has students), the fields of the code of the section are read only, and if it is
        offered by a unit in one of its offers, the ones that the unit decides: they take the
        values of the section, whatever a request sends, also invalid ones (#179), so they are not
        validated, and store_in() keeps the values of the section too """
        self.single = True
        self.locked = locked
        self.fixed = set(SECTION_CODE_FIELDS if locked else ()) | set(
            OFFERED_FIELDS if offered else ())
        self.number.label.text = gettext('Section number')
        self.number.render_kw = { **self.number.render_kw, 'pattern': NUMBER_PATTERN,
            'maxlength': 3 }
        for name in self.fixed:
            field = getattr(self, name)
            # The values of the section (the obj of the form), never the ones of the request nor
            # their errors: a text that is not a number would fail int() later
            field.data, field.raw_data, field.process_errors = field.object_data, [], []
            field.validators = []
            # A select has no read only state, so the term and the institution are disabled (not
            # sent)
            state = 'disabled' if isinstance(field, wtforms.SelectField) else 'readonly'
            field.render_kw = { **(field.render_kw or {}), state: True }
            # An example in an empty field that nobody fills would look like its value
            field.render_kw.pop('placeholder', None)
        # A section without year shows an empty field
        if self.year.data == NO_YEAR and ('year' in self.fixed or not self.is_submitted()):
            self.year.data = None

    def choose_repo(self, section: CourseSection, courses: list):
        """ Offer the given courses of repos (RepoCourse) for the section, and none if a unit offers
        it. A request without the field keeps the one of the section """
        self.course_id.choices = choices([
            *([('', gettext('(No repository)'))] if section.offer_id is not None else []),
            *((str(course.id), repo_label(section, course)) for course in courses)])

    def validate(self, extra_validators=None) -> bool:
        """ Check the fields, and the rules between them: the weeks of a section that is not
        indefinite, the numbers, the dates in order, and at least one method of enrollment """
        valid = super().validate(extra_validators)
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
        if not self.self_enroll.data and not self.manual_enroll.data:
            self.manual_enroll.errors.append(gettext('Choose at least one method of enrollment.'))
            valid = False
        return self.check_units() and valid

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
        the field is empty. The fixed fields keep the values of the section """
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
        section.password = self.password.data or None

def check_repo(form: SectionForm, section: CourseSection) -> bool:
    """ Return whether the section may show the course of the repo of the valid form, or add the
    error to the form """
    error = repo_error(section, chosen_course(form))
    if error:
        form.course_id.errors = [*form.course_id.errors, error]
    return error is None

def chosen_course(form: SectionForm) -> RepoCourse | None:
    """ Return the course of the repo that the valid form chooses, or None """
    return form.course_id.data and db.session.get(RepoCourse, form.course_id.data)

def update_changes(section: CourseSection) -> tuple:
    """ Return the changes of the last version of the course of the section that its professor
    confirms before the update: the ones of the pages that its students answered
    (section_changes()), and the ones of the dates of its contents (date_changes()), each of
    them None if the versions cannot be compared """
    old_course = CourseController.section_course(section)
    new_course = CourseController.load_course(section.course)
    dates = (date_changes(CourseDates(old_course, section), CourseDates(new_course, section))
        if old_course and new_course else None)
    return section_changes(section, new_course), dates

def edit_changes(old_values: dict, old_password: str | None, section: CourseSection) -> dict:
    """ Return what the form changed in the section, stored already, from its old values
    (CourseSection.values()) and password, for the activity log, as {field: [old, new]}. The
    password tells only whether it had one and has one, also when another one replaced it """
    new_values = section.values()
    changes = { name: [old, new_values[name]]
        for name, old in old_values.items() if old != new_values[name] }
    if section.password != old_password:
        changes['password'] = [old_values['password'], new_values['password']]
    return changes

def confirm_settings(section: CourseSection, form: SectionForm):
    """ Return the page that asks the professor to confirm the form of the section, with the dates
    of its contents that it changes for its students, and what they lose with another repo, or None
    if there is nothing to confirm. It has the form in hidden fields, also the password of the
    section, so the browser does not store the page """
    course = chosen_course(form)
    moved = course != section.course
    dates = period_changes(section, { name: getattr(form, name).data for name in PERIOD_FIELDS },
        moved, last_version(section, course) if moved else None)
    repo = repo_changes(section, course)
    if dates is None and repo is None:
        return None
    number = section.padded_number()
    return flask.render_template('section_dates.html', it={
        'title': gettext('Repository of section %(number)s', number=number) if moved
            else gettext('Dates of section %(number)s', number=number),
        'user': flask.session.get('user'),
        'section': section,
        'fields': form.sent_values(),
        'changes': dates,
        'moved': moved,
        'lost': repo.lost if repo else [],
        'pages': page_warnings(repo.pages if repo else []),
        'breadcrumbs': [
            { 'href': flask.url_for('get_index', _anchor='taught_courses'),
                'text': section.course_name },
            { 'href': flask.url_for('get_section', section_id=section.id),
                'text': section_code(section) }],
    }), 200, NO_STORE

def page_warnings(changes: list | None) -> list | None:
    """ Return the changes of the pages that the students answered (section_changes()) with their
    texts, [(page, [text])] """
    return None if changes is None else [(page, [warning_text(code, params)
        for code, params in page_changes]) for page, page_changes in changes]

def store_settings(section: CourseSection, form: SectionForm) -> bool:
    """ Store the valid form in the section, with the course of its repo, log what changed, and
    tell the professor. Return False, with the error, if it could not be stored """
    old_values, old_password = section.values(), section.password
    old_course, old_commit, course = section.course, section.commit, chosen_course(form)
    moved = course != old_course
    if moved:
        if course is not None and not SectionController.prepare(course, course.commit):
            return False
        show_repo(section, course)
    form.store_in(section, form.number.numbers()[0])
    first_time, section.configured = not section.configured, True
    if not SectionController.save(form):
        return False
    SectionAssistant.refresh(section)
    db.session.commit()
    changes = edit_changes(old_values, old_password, section)
    if first_time:
        changes['configured'] = [False, True]
    if moved:
        changes['repo'] = [repo and repo.repo_path() for repo in (old_course, course)]
        changes['commit'] = [old_commit, section.commit]
        SectionController.release(old_course, old_commit)
    if changes:
        log_event('section_edit', { 'section_id': section.id, 'changes': changes },
            course=section.course_name, section_code=section_code(section))
    flask.flash(gettext('Section %(number)s of %(name)s saved.', number=section.padded_number(),
        name=section.course_name), 'success')
    if moved and course is not None:
        SectionController.tell_drafts(course)
    return True

class SectionController:
    """ Routes of the sections: offer a course in a new section, show and edit a section and its
    assessment scheme, update it, and enroll in it """

    @staticmethod
    def create(name: str):
        """ Show the form of a new section of the prepared course of the given name, and offer the
        course in that section, which shows the commit of the last pull of its repo, with an
        assessment scheme of its own, whose weights are the defaults for a course with concepts
        or without them (default_weights()) """
        repo_course = SectionController.own_course(name)
        form = SectionForm()
        # The course of the URL
        del form.course_id
        if form.validate_on_submit():
            numbers = form.number.numbers()
            if CourseSection.count(repo_course.id) + len(numbers) > MAX_SECTIONS_PER_COURSE:
                flask.flash(gettext('The course %(name)s has too many sections.', name=name),
                    'error')
                return flask.redirect(flask.url_for('get_index'))
            sections, weights = [], first_weights(repo_course)
            for number in numbers:
                section = CourseSection(course=repo_course, commit=repo_course.commit,
                    assessment_scheme=AssessmentScheme(weights=weights))
                section.professor_ids = [User.logged_id()]
                form.store_in(section, number)
                sections.append(section)
            if (are_free(form, repo_course, sections[0], numbers)
                    and SectionController.prepare(repo_course, repo_course.commit)
                    and SectionController.save(form, sections)):
                return finish_offer(repo_course, sections)
        return new_section_page(form, repo_course)

    @staticmethod
    def show(section_id: int):
        """ Show the page of a section of the logged professor, with the progress of its students
        and its forms, and save the form of the section, confirmed first (confirm=1) if it changes
        the dates of the contents for students with progress (period_changes()), or takes graded
        contents from them with another repo (repo_changes()), whose Cancel (cancel) goes back to
        the form of the stored section. A scheme with a name in the URL (?scheme=<id>) shows in the
        Assessment tab, read only, which the section may use or copy instead of its own """
        if flask.request.method == 'POST':
            # Its unit may be deleting it, or changing it in its offer
            CourseSection.lock(section_id)
        section = SectionController.own_section(section_id)
        if 'cancel' in flask.request.form:
            return flask.redirect(flask.url_for('get_section', section_id=section.id,
                _anchor='settings'))
        shown = SectionController.shown_scheme(section)
        if shown is not None and flask.request.method == 'GET':
            return SectionController.render(SectionController.section_form(section, sent=False),
                section, assessment_form(section, User.logged_id(), sent=False, shown=shown),
                tab='assessment')
        form = SectionController.section_form(section)
        if form.validate_on_submit() and check_repo(form, section):
            if (flask.request.form.get('confirm') != '1'
                    and (page := confirm_settings(section, form)) is not None):
                return page
            if store_settings(section, form):
                return flask.redirect(flask.url_for('get_index', _anchor='taught_courses'))
        return SectionController.render(form, section,
            tab='settings' if form.is_submitted() else None)

    @staticmethod
    def section_form(section: CourseSection, sent: bool = True) -> SectionForm:
        """ Return the form of the section, with its values, or the ones of the request if it was
        sent (not for the forms of the other tabs), whose code is read only if the section has
        students, or work of the ones who were withdrawn """
        form = SectionForm(obj=section, **({} if sent else { 'formdata': None }))
        form.choose_repo(section, available_courses(section, User.logged_id()))
        form.edit_one(has_student_work(section), offered=section.offer_id is not None)
        return form

    @staticmethod
    def shown_scheme(section: CourseSection) -> AssessmentScheme | None:
        """ Return the scheme with a name of the URL (?scheme=<id>) that the section may use
        instead of its own, or None """
        scheme_id = flask.request.args.get('scheme', type=int)
        if scheme_id is None:
            return None
        return next((scheme for scheme in choosable_roots(section, User.logged_id())
            if scheme.id == scheme_id), None)

    @staticmethod
    def apply_assessment(section_id: int):
        """ Apply the form of the schemes of a section of the logged professor (AssessmentForm),
        delete its schemes without name that it left unused, log the tree of the scheme of the
        section before and after the change (assessment_apply), which backs the agreement of the
        students on it, tell which other sections the changes apply to, and go back to the
        Assessment tab of the page of the section, or show the form again with its errors """
        section = SectionController.own_section(section_id)
        form = assessment_form(section, User.logged_id())
        if form.validate_on_submit():
            before = tree_values(section.assessment_scheme)
            stored = [entry.stored for entry in (*form.entries, *form.rubric_items.rubrics,
                *form.rubric_items.scales) if entry.stored is not None]
            values = [item.values() for item in stored]
            form.store()
            if not SectionController.commit_schemes(section):
                form.form_errors.append(gettext('Another assessment scheme, rubric, or scale has'
                    ' one of these names. Change it and apply again.'))
            else:
                changed = [item for item, old in zip(stored, values) if item.values() != old]
                SectionController.applied(section, before, changed)
                return flask.redirect(flask.url_for('get_section', section_id=section.id,
                    _anchor='assessment'))
        return SectionController.render(SectionController.section_form(section, sent=False),
            section, form, tab='assessment')

    @staticmethod
    def use_scheme(section_id: int):
        """ Make a section of the logged professor use another scheme with a name
        (SchemeChoiceForm), if it keeps the grades of its tasks (choose_scheme()), log it as an
        assessment_apply, and go back to the Assessment tab of its page, or show the scheme again
        with the errors """
        section = SectionController.own_section(section_id)
        form = SchemeChoiceForm()
        scheme = next((scheme for scheme in choosable_roots(section, User.logged_id())
            if scheme.id == form.scheme_id.data), None) if form.validate_on_submit() else None
        if scheme is None:
            flask.abort(400)
        before = tree_values(section.assessment_scheme)
        errors = choose_scheme(section, scheme)
        if not errors and SectionController.commit_schemes(section):
            SectionController.applied(section, before, [])
            return flask.redirect(flask.url_for('get_section', section_id=section.id,
                _anchor='assessment'))
        db.session.rollback()
        for error in errors or [gettext('The scheme could not be applied. Try again.')]:
            flask.flash(error, 'error')
        return flask.redirect(flask.url_for('get_section', section_id=section.id,
            scheme=scheme.id, _anchor='assessment'))

    @staticmethod
    def commit_schemes(section: CourseSection) -> bool:
        """ Delete the schemes, rubrics, and scales without name of the section that a change left
        unused, and commit the change. Return False, after a rollback, if another scheme, rubric,
        or scale took a name meanwhile """
        try:
            db.session.flush()
            remove_unused(section.id)
            remove_unused_items(section.id)
            db.session.commit()
            return True
        except IntegrityError:
            db.session.rollback()
            return False

    @staticmethod
    def applied(section: CourseSection, before: dict, changed: list) -> None:
        """ Log the tree of the scheme of the section before and after a change, if it changed,
        and tell the professor that it was applied, also to the other sections that use the
        changed schemes, rubrics, or scales """
        after = tree_values(section.assessment_scheme)
        if after != before:
            log_event('assessment_apply', { 'section_id': section.id, 'before': before,
                'after': after }, course=section.course_name, section_code=section_code(section))
        flask.flash(gettext('Assessment of section %(number)s of %(name)s applied.',
            number=section.padded_number(), name=section.course_name), 'success')
        schemes = [item.id for item in changed if isinstance(item, AssessmentScheme)]
        rubrics = { item.id for item in changed if isinstance(item, Rubric) }
        scales = { item.id for item in changed if isinstance(item, Scale) }
        users = { other.id: other for other in (*sections_using(schemes),
            *sections_using_items(rubrics, scales)) } if changed else {}
        others = [section_label(other) for other in sorted(users.values(), key=lambda s: s.id)
            if other.id != section.id]
        if others:
            flask.flash(gettext('The changes also apply to the sections that use the same'
                ' schemes, whose students must agree to them too: %(sections)s.',
                sections=', '.join(others)), 'warning')

    @staticmethod
    def check_scheme_name(section_id: int):
        """ Answer whether a name of a scheme, rubric, or scale (?name=...) is free for the form
        of the schemes of a section of the logged professor: no other scheme, rubric, or scale,
        by the kind of the given ref, has it, without regard to case, but the one of the ref
        (?ref=s<id>, r<id>, l<id>, or the ref of a new one), as JSON: {available, error} """
        SectionController.own_section(section_id)
        name = flask.request.args.get('name', '', type=str).strip()
        ref = flask.request.args.get('ref', '', type=str)[:12]
        if len(name) > MAX_NAME_LENGTH:
            return { 'available': False, 'error': gettext('A name has at most %(max)d'
                ' characters.', max=MAX_NAME_LENGTH) }
        error = taken_name_error(name, ref) if name else None
        return { 'available': error is None, 'error': error or '' }

    @staticmethod
    def update(section_id: int):
        """ Make the section show the last version of its course, the commit of the last pull of
        its repo, and release its old commit if no other section shows it. If the changes of
        the pages would affect the answers that its students gave to their questions, the dates of
        its contents change, or they cannot be compared, the professor confirms it first (confirm=1
        in the form). The page of the section sends return_to=section, so the professor goes back
        to it, and the home page sends nothing """
        section = SectionController.own_section(section_id)
        repo_course = section.course
        # A section without a repo has no button to update it
        if repo_course is None:
            flask.abort(404)
        old_commit, new_commit = section.commit, repo_course.commit
        # Only this value is read, never a URL of the request, which would be an open redirect
        to_page = flask.request.form.get('return_to') == 'section'
        if repo_course.hidden:
            flask.flash(gettext('The repository of %(name)s does not have the course anymore.',
                name=repo_course.name), 'error')
        elif old_commit == new_commit:
            flask.flash(gettext('Section %(number)s of %(name)s already shows the last version.',
                number=section.padded_number(), name=repo_course.name), 'info')
        elif (flask.request.form.get('confirm') != '1'
                and (changes := update_changes(section)) != ([], [])):
            return SectionController.confirm_update(section, *changes, to_page)
        elif SectionController.prepare(repo_course, new_commit):
            section.commit = new_commit
            SectionAssistant.refresh(section)
            db.session.commit()
            SectionController.release(repo_course, old_commit)
            log_event('section_update', { 'section_id': section.id,
                'commit': [old_commit, new_commit] }, course=repo_course.name,
                section_code=section_code(section))
            flask.flash(gettext('Section %(number)s of %(name)s updated.',
                number=section.padded_number(), name=repo_course.name), 'success')
            SectionController.tell_drafts(repo_course)
        return flask.redirect(SectionController.back_url(section, to_page))

    @staticmethod
    def tell_drafts(repo_course: RepoCourse):
        """ Tell the professor the problems of the last version of the course that are drafts, and
        the ones whose languages are not the ones of the course, up to MAX_REPORTED_NAMES of each,
        after a section takes that version: its students do not see them. The other professors, who
        do not own the repo, do not see them either """
        course = (CourseController.load_course(repo_course)
            if repo_course.owned_by(User.logged_id()) else None)
        if course is None:
            return
        values = problem_values(course)
        conflicts = language_conflicts_of(values)
        drafts = drafts_of(values) - conflicts
        # In the order of the course page
        names = [name for name in values if name in drafts]
        if names:
            flask.flash(ngettext('This version of %(name)s has a problem that is a draft, which the'
                ' students do not see: %(problems)s.', 'This version of %(name)s has %(num)s'
                ' problems that are drafts, which the students do not see: %(problems)s.',
                len(names), name=repo_course.name, problems=reported_names(names)), 'warning')
        names = [name for name in values if name in conflicts]
        if names:
            flask.flash(ngettext('This version of %(name)s has a problem without languages in'
                ' common with the course, which the students do not see: %(problems)s.', 'This'
                ' version of %(name)s has %(num)s problems without languages in common with the'
                ' course, which the students do not see: %(problems)s.',
                len(names), name=repo_course.name, problems=reported_names(names)), 'warning')

    @staticmethod
    def back_url(section: CourseSection, to_page: bool) -> str:
        """ Return where the professor goes after the update of the section, or its Cancel: the
        page of the section if to_page, or else their taught courses in the home page """
        if to_page:
            return flask.url_for('get_section', section_id=section.id)
        return flask.url_for('get_index', _anchor='taught_courses')

    @staticmethod
    def confirm_update(section: CourseSection, changes: list | None, dates: list | None,
            to_page: bool):
        """ Ask the professor to confirm the update of the section, with the changes of its pages
        that would affect the answers of its students ([(page, [(code, params)])]), and the ones of
        the dates of its contents (DateChange), or None if they could not be compared. The form of
        the confirmation, and its Cancel, go back where the update came from (to_page) """
        return flask.render_template('section_update.html', it={
            'title': gettext('Update section %(number)s', number=section.padded_number()),
            'user': flask.session.get('user'),
            'section': section,
            'changes': page_warnings(changes),
            'dates': dates,
            'return_to': 'section' if to_page else None,
            'back_url': SectionController.back_url(section, to_page),
        })

    @staticmethod
    def enroll(section_id: int):
        """ The logged user enrolls in an open section, with its password if it has one. Failed
        passwords are limited as logins (LoginAttempt), so they cannot be guessed """
        user_id = User.logged_id()
        if not user_id:
            flask.abort(401)
        section = CourseSection.find(section_id)
        if not section or not section.is_open():
            flask.abort(404)
        name = section.course_name
        password = flask.request.form.get('password', '')
        # Each section limits the attempts of each user, by their id, which is short
        key, address = f'section:{section.id}:{user_id}', flask.request.remote_addr
        overlap = Enrollment.find_overlap(section, user_id)
        enrolled = overlap is not None
        if overlap == section:
            flask.flash(gettext('You are enrolled in %(name)s already.', name=name), 'info')
        elif overlap:
            flask.flash(gettext('You are enrolled in section %(code)s of %(name)s, whose dates'
                ' overlap with the ones of section %(other)s.', code=section_code(overlap),
                name=name, other=section_code(section)), 'info')
        elif not section.has_started():
            flask.flash(gettext('The enrollment in %(name)s opens on %(date)s.', name=name,
                date=section.start_date.isoformat()), 'info')
        elif LoginAttempt.is_blocked(key, address):
            log_event('course_enroll_failed', { 'section_id': section.id, 'blocked': True },
                course=name, section_code=section_code(section))
            flask.flash(gettext('Too many failed attempts. Try again later.'), 'error')
        elif len(password) > MAX_PASSWORD_LENGTH or not section.check_password(password):
            LoginAttempt.record_failure(key, address)
            log_event('course_enroll_failed', { 'section_id': section.id }, course=name,
                section_code=section_code(section))
            flask.flash(gettext('The enrollment password is not valid.'), 'error')
        elif Enrollment.add(section, user_id, self_enrolled=True):
            enrolled = True
            LoginAttempt.clear(key, address)
            log_event('course_enroll', { 'section_id': section.id }, course=name,
                section_code=section_code(section))
            flask.flash(gettext('You are enrolled in %(name)s, section %(number)s.', name=name,
                number=section.padded_number()), 'success')
        # The home page shows the list of the course: enrolled, or still available
        return flask.redirect(flask.url_for('get_index',
            _anchor='enrolled_courses' if enrolled else 'available_courses'))

    @staticmethod
    def own_course(name: str) -> RepoCourse:
        """ Return the prepared course of the given name of the logged professor: the one in the
        repo that the URL chooses (?repo=<id>), or else in the last repo of theirs that has it.
        Stop the request with 404 if it does not exist, or with 403 if it is in no repo of theirs
        """
        viewer = CourseViewer(name)
        if not viewer.courses:
            flask.abort(404)
        if not has_role('professor') or not viewer.owned:
            flask.abort(403)
        repo_id = flask.request.args.get('repo', type=int)
        prepared = [repo_course for repo_course in viewer.owned if not repo_course.hidden
            and repo_id in (None, repo_course.repo_id)]
        if not prepared:
            flask.abort(404)
        return prepared[0]

    @staticmethod
    def own_section(section_id: int) -> CourseSection:
        """ Return the section of the given id if the logged professor teaches it, whoever owns the
        repo of its course, or else stop the request with 404 if it does not exist, or 403 """
        section, user_id = CourseSection.find(section_id), User.logged_id()
        if not user_id or not section:
            flask.abort(404)
        if not has_role('professor') or not section.is_taught_by(user_id):
            flask.abort(403)
        return section

    @staticmethod
    def prepare(repo_course: RepoCourse, commit: str) -> bool:
        """ Keep the commit in the clone of the repo of the course (CourseRepo.keep_commit()), so
        the students of the section see it even after a pull that drops it. Return False, with a
        message, if it could not be done """
        try:
            repo_course.repo.clone().keep_commit(commit)
            return True
        except (GitError, ValueError):
            app.logger.exception('could not keep the commit %s of %s', commit, repo_course.name)
            flask.flash(gettext('The version of the course could not be prepared. Pull the'
                ' repository and try again.'), 'error')
            return False

    @staticmethod
    def release(repo_course: RepoCourse | None, commit: str | None):
        """ Release the commit that a section showed, if it had a repo, and no other section of the
        repo shows it anymore, so a pull may drop it (CourseRepo.release_commit()). A failure is
        logged, and the clone keeps the commit """
        if repo_course is None or CourseSection.shows_commit(repo_course.repo_id, commit):
            return
        try:
            repo_course.repo.clone().release_commit(commit)
        except (GitError, ValueError):
            app.logger.exception('could not release the commit %s of %s', commit,
                repo_course.name)

    @staticmethod
    def save(form: SectionForm, new_sections: list = ()) -> bool:
        """ Store the new sections, or the changes of a section, all or none. Return False, with
        the error in the form, if the course has another section with the same code: the same
        year, term, campus code, and number (e.g. a professor saved it meanwhile), or if somebody
        deleted its institution or a unit of it meanwhile """
        db.session.add_all(new_sections)
        try:
            db.session.commit()
            return True
        except IntegrityError as error:
            db.session.rollback()
            constraint = error.orig.diag.constraint_name
            if constraint == 'course_sections_institution_id_fkey':
                form.institution_id.errors.append(gettext('This institution was deleted. Choose'
                    ' another one.'))
                return False
            if constraint == 'section_units_unit_id_fkey':
                form.unit_ids.errors.append(gettext('An academic unit was deleted. Choose the'
                    ' units again.'))
                return False
            form.number.errors.append(gettext(
                'The course has another section with this number in the same year, term, and'
                ' campus code, maybe of another professor.'))
            return False

    @staticmethod
    def render(form: SectionForm, section: CourseSection, assessment: AssessmentForm = None,
            tab: str = None, roster: SectionRoster = None):
        """ Show the page of the section: the progress of its students in its exercises, in its
        concepts, and in its other tasks, the students themselves (Students, the given roster, or
        else a new one), the form of the section (Settings), and the form of its assessment schemes
        (Assessment, the given one, or else a new one), each one in a tab. The given tab (students,
        settings, or assessment) is selected after the professor sent its form, e.g. with errors.
        The form has the password of the section, whatever the tab, so the browser does not store
        the page """
        name = section.course_name
        assessment = assessment or assessment_form(section, User.logged_id(), sent=False)
        course = CourseController.section_course(section)
        roster, progress = roster or SectionRoster(section), section_progress(section)
        viewer = CourseViewer(name)
        sections = viewer.taught
        return flask.render_template('section.html', it={
            **form_values(form, name),
            'title': gettext('Section %(number)s of %(name)s', number=section.padded_number(),
                name=name),
            'section': section,
            'offered': section if section.offer_id is not None else None,
            'section_code': section_code(section),
            # The version of the course of the section for the header of its page, None if it
            # cannot be loaded, with the average of the grades of its students
            'header_course': course,
            'average': section_average(section, course) if course else None,
            # The sections of the course that the professor teaches with their labels, whose pages
            # the buttons below the header open, and the repos whose last pull they open, without
            # section
            'sections': sections,
            'section_labels': section_labels(sections),
            'whole_courses': viewer.whole_choices(),
            # The tables of the exercises and the concepts of the version of the course of the
            # section with the grades of its students (section_progress.py), None if that version
            # cannot be loaded
            'progress': progress,
            # The enrolled and invited students, in its Students tab (roster_controller.py)
            'roster': roster,
            # The form that opens the signature sheets of those students, in the same tab, and the
            # least signatures that it takes
            'signature_form': SignatureForm(formdata=None),
            'least_signatures': least_count(roster.rows),
            # The form of the schemes of the section, in its Assessment tab, its schemes as the page
            # shows them, and the schemes with a name that it may use instead
            'assessment': assessment,
            'scheme_fieldsets': SchemeFieldsets(assessment),
            'scheme_choices': choosable_roots(section, User.logged_id()),
            'scheme_choice': SchemeChoiceForm(formdata=None),
            # Its assistants, in its Settings tab (assistant_controller.py)
            'assistants': SectionAssistant.of_section(section.id),
            # The tab that the server selects: the one of the form that was sent, or else
            # first_tab(). The script of the page selects the one of the URL instead, e.g. #settings
            # from the Edit icon of the home page
            'selected_tab': tab or first_tab(section, progress),
        }), 200, NO_STORE

def first_tab(section: CourseSection, progress: dict | None) -> str:
    """ Return the tab that the page of the section opens in: its settings until its professor saves
    them, and then the first one that it has. A section without a repo has no exercises """
    if not section.configured:
        return 'settings'
    if section.course is not None:
        return 'exercises'
    return 'others' if progress and progress['others'] else 'students'

def are_free(form: SectionForm, repo_course: RepoCourse, section: CourseSection,
        numbers: list) -> bool:
    """ Return whether no section of the course has the numbers in the year, term, and campus
    code of the given section, or add the error to the form """
    taken = taken_numbers(repo_course.name, section, numbers)
    if taken:
        form.number.errors = [*form.number.errors, ngettext('The course has another section'
            ' with the number %(numbers)s in the same year, term, and campus code, maybe of'
            ' another professor.',
            'The course has other sections with the numbers %(numbers)s in the same year,'
            ' term, and campus code, maybe of other professors.', len(taken),
            numbers=padded_numbers(taken))]
    return not taken

def finish_offer(repo_course: RepoCourse, sections: list):
    """ Log the sections where a professor offered their course, stored already, tell it, and
    go to the sections that they teach """
    for section in sections:
        log_event('section_create', { 'section_id': section.id, **section.values(),
            'commit': section.commit,
            'assessment_scheme': section.assessment_scheme.values() },
            course=repo_course.name, section_code=section_code(section))
    flask.flash(ngettext('Course %(name)s offered in section %(numbers)s.',
        'Course %(name)s offered in sections %(numbers)s.', len(sections),
        name=repo_course.name, numbers=padded_numbers([section.number
            for section in sections])), 'success')
    SectionController.tell_drafts(repo_course)
    return flask.redirect(flask.url_for('get_index', _anchor='taught_courses'))

def new_section_page(form: SectionForm, repo_course: RepoCourse):
    """ Show the form of a new section of the course. It has the password that the professor wrote,
    if it comes back with errors, so the browser does not store the page """
    return flask.render_template('section.html', it={
        **form_values(form, repo_course.name),
        'title': gettext('Offer %(name)s in a new section', name=repo_course.name),
        'section': None,
        # The version that the students of the new section will see
        'commit': repo_course.commit,
    }), 200, NO_STORE

def form_values(form: SectionForm, name: str) -> dict:
    """ Return the values of the pages with the form of a section of the course of the given name,
    new or not """
    return {
        'user': flask.session.get('user'),
        'form': form,
        'course_name': name,
        # Weeks of each duration, and the days without lessons of each institution, so section.js
        # estimates the end and archive dates
        'weeks': DURATION_WEEKS,
        'max_units': MAX_SECTION_UNITS,
        'calendar': form_calendar(MIN_YEAR, MAX_YEAR),
        'breadcrumbs': [{ 'href': flask.url_for('get_index'), 'text': name }],
    }
