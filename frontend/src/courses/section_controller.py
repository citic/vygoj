""" Sections (groups) of courses: the form where a professor offers a prepared course in a new
section, the page of a section for its professor, with the progress of its students and its form,
the update of a section to the last version of its course, and the enrollment of users in the open
sections (courses/course_section.py) """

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
from courses.course_section import (DURATION_WEEKS, DURATIONS, MAX_CAMPUS_LENGTH, MAX_COST,
    MAX_INSTITUTION_LENGTH, MAX_NUMBER, MAX_WEEKS, MAX_YEAR, MAX_SECTIONS_PER_COURSE, MIN_NUMBER,
    MIN_WEEKS, MIN_YEAR, MODALITIES, NO_YEAR, SECTION_CODE_FIELDS, SECTION_FIELDS, TERMS,
    CourseSection, section_code, taken_numbers)
from courses.concept_assessment import DEFAULT_SCALE
from courses.grading_scheme import (COMPONENT_FIELDS, DIMENSION_FIELDS, GRADING_FIELDS,
    LEVEL_FIELDS, MAX_LEVEL_POINTS, MAX_LOCK_MINUTES, MIN_LOCK_MINUTES, TOTAL_WEIGHT)
from courses.repo_course import RepoCourse
from courses.section_grade import COMPONENT_WEIGHTS
from courses.section_progress import section_progress
from db import db
from forms import choices
from pages.page_changes import section_changes
from repos.git_repo import GitError
from users import MAX_PASSWORD_LENGTH, LoginAttempt, User, has_role

# Numbers of the sections that the form of a new section offers at once, with up to 3 digits and
# separated by spaces, e.g. 003 005 006, and the most of them in a form
NUMBERS_PATTERN = r'\s*[0-9]{1,3}( +[0-9]{1,3})*\s*'
MAX_NUMBERS = 20
# Number of the section in the form of a section that exists
NUMBER_PATTERN = r'\s*[0-9]{1,3}\s*'
# Code of the campus: up to 2 digits (MIN_CAMPUS_CODE to MAX_CAMPUS_CODE), or empty for 00
CAMPUS_CODE_PATTERN = r'\s*[0-9]{0,2}\s*'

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

class CampusCodeField(wtforms.StringField):
    """ The code of the campus of a section in a text field, with 2 digits, e.g. 01: a number field
    would drop the zero at the left. An empty field is the code 0 """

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

def weight_field(label, kind: str, defaults: tuple) -> wtforms.IntegerField:
    """ Return the field of the weight of a grading component or of a dimension (its kind), an
    integer percentage, by default its weight in the given defaults ((kind, weight), ...) """
    return wtforms.IntegerField(label, default=dict(defaults)[kind],
        validators=[validators.InputRequired(), validators.NumberRange(0, TOTAL_WEIGHT)])

def points_field(level: int) -> wtforms.IntegerField:
    """ Return the field of the points of the given level of the assessments of concepts """
    return wtforms.IntegerField(lazy_gettext('Level %(level)d', level=level),
        default=DEFAULT_SCALE.level_points[level], validators=[validators.InputRequired(),
            validators.NumberRange(0, MAX_LEVEL_POINTS)])

def padded_numbers(numbers: list) -> str:
    """ Return the numbers of sections with 3 digits, separated by spaces, e.g. 003 005 """
    return ' '.join(f'{number:03d}' for number in numbers)

class SectionForm(flask_wtf.FlaskForm):
    """ The data of a section that its professor fills when they offer a course or edit the
    section, with its grading scheme. Sizes and ranges are the ones of the columns. The year and the
    campus code are optional (0 without them). The password is never shown: it is stored as a
    hash, and an empty field keeps the stored one """
    duration = wtforms.SelectField(lazy_gettext('Duration'),
        validators=[validators.InputRequired()], default='semester',
        choices=choices(DURATIONS.items()))
    weeks = wtforms.IntegerField(lazy_gettext('Weeks'),
        validators=[validators.Optional(), validators.NumberRange(MIN_WEEKS, MAX_WEEKS)])
    year = wtforms.IntegerField(lazy_gettext('Year'),
        validators=[validators.Optional(), validators.NumberRange(MIN_YEAR, MAX_YEAR)])
    term = wtforms.SelectField(lazy_gettext('Term'),
        choices=choices([('', lazy_gettext('No term')), *((term, term) for term in TERMS)]))
    start_date = wtforms.DateField(lazy_gettext('Start date'), validators=[validators.Optional()])
    end_date = wtforms.DateField(lazy_gettext('End date'), validators=[validators.Optional()])
    archive_date = wtforms.DateField(lazy_gettext('Archive date'),
        validators=[validators.Optional()])
    # The examples of the institution and campus are names, not translated
    institution = wtforms.StringField(lazy_gettext('Institution'),
        validators=[validators.Length(max=MAX_INSTITUTION_LENGTH)],
        render_kw={'placeholder': 'Universidad de Costa Rica'})
    campus = wtforms.StringField(lazy_gettext('Campus'),
        validators=[validators.Length(max=MAX_CAMPUS_LENGTH)],
        render_kw={'placeholder': 'Sede Rodrigo Facio'})
    # Optional() first: a request without the field must not reach the Regexp with an integer
    campus_code = CampusCodeField(lazy_gettext('Campus code'),
        validators=[validators.Optional(), validators.Regexp(f'^{CAMPUS_CODE_PATTERN}$',
            message=lazy_gettext('Write a code of up to 2 digits, e.g. 11.'))],
        render_kw={'inputmode': 'numeric', 'pattern': CAMPUS_CODE_PATTERN, 'maxlength': 2,
            'placeholder': '11'})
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
    new_password = wtforms.PasswordField(lazy_gettext('Enrollment password'),
        validators=[validators.Length(max=MAX_PASSWORD_LENGTH)])
    remove_password = wtforms.BooleanField(lazy_gettext('Remove the password'))
    manual_enroll = wtforms.BooleanField(lazy_gettext('Manual enrollment by the professor'))
    cost = wtforms.DecimalField(lazy_gettext('Cost'), places=2, default=0,
        validators=[validators.InputRequired(), validators.NumberRange(0, MAX_COST)])
    currency = wtforms.SelectField(lazy_gettext('Currency'), choices=[],
        validators=[validators.InputRequired()])
    # The grading scheme of the section (GRADING_FIELDS): the weights of its components and of the
    # dimensions of the concepts, integer percentages that sum TOTAL_WEIGHT each, the points of
    # each level, which never go down from a level to the next one, and the lock minutes
    activities_weight = weight_field(lazy_gettext('Activities'), 'activities', COMPONENT_WEIGHTS)
    concepts_weight = weight_field(lazy_gettext('Concepts'), 'concepts', COMPONENT_WEIGHTS)
    explains_weight = weight_field(lazy_gettext('Explains'), 'explains',
        DEFAULT_SCALE.dimension_weights)
    applies_weight = weight_field(lazy_gettext('Applies'), 'applies',
        DEFAULT_SCALE.dimension_weights)
    transfers_weight = weight_field(lazy_gettext('Transfers'), 'transfers',
        DEFAULT_SCALE.dimension_weights)
    level0_points = points_field(0)
    level1_points = points_field(1)
    level2_points = points_field(2)
    level3_points = points_field(3)
    lock_minutes = wtforms.IntegerField(lazy_gettext('Minutes that close an assessment'),
        default=DEFAULT_SCALE.lock_minutes, validators=[validators.InputRequired(),
            validators.NumberRange(MIN_LOCK_MINUTES, MAX_LOCK_MINUTES)])
    save = wtforms.SubmitField(lazy_gettext('Save'))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # The currencies are a setting of the server, read in the request
        self.currency.choices = choices((code, code) for code in app.config['SECTION_CURRENCIES'])
        # True in the form of a section that exists, which has one number, and if that section has
        # students, so the fields of its code cannot change
        self.single = False
        self.locked = False
        if not self.is_submitted():
            if self.year.data is None:
                self.year.data = datetime.date.today().year
            if self.weeks.data is None:
                self.weeks.data = DURATION_WEEKS.get(self.duration.data)

    def edit_one(self, locked: bool):
        """ Make the form edit a section that exists, with one number. If it is locked (the
        section has students), the fields of the code of the section are read only: they take the
        values of the section, whatever a request sends, also invalid ones (#179), so they are not
        validated, and store_in() keeps the values of the section too """
        self.single = True
        self.locked = locked
        self.number.label.text = gettext('Section number')
        self.number.render_kw = { **self.number.render_kw, 'pattern': NUMBER_PATTERN,
            'maxlength': 3 }
        if locked:
            for name in SECTION_CODE_FIELDS:
                field = getattr(self, name)
                # The values of the section (the obj of the form), never the ones of the request
                # nor their errors: a text that is not a number would fail int() later
                field.data, field.raw_data, field.process_errors = field.object_data, [], []
                field.validators = []
                # A select has no read only state, so the term is disabled (not sent)
                state = 'disabled' if isinstance(field, wtforms.SelectField) else 'readonly'
                field.render_kw = { **(field.render_kw or {}), state: True }
        # A section without year shows an empty field
        if self.year.data == NO_YEAR and (locked or not self.is_submitted()):
            self.year.data = None

    def validate(self, extra_validators=None) -> bool:
        """ Check the fields, and the rules between them: the weeks of a section that is not
        indefinite, the numbers, the dates in order, and at least one method of enrollment """
        valid = super().validate(extra_validators)
        if self.duration.data != 'indefinite' and self.weeks.data is None and not self.weeks.errors:
            self.weeks.errors.append(gettext('Write the weeks of the section.'))
            valid = False
        if not self.number.errors and not self.check_numbers():
            valid = False
        start, end = self.start_date.data, self.end_date.data
        if start and end and end < start:
            self.end_date.errors.append(gettext('The end date must not be before the start date.'))
            valid = False
        archive, last = self.archive_date.data, end or start
        if archive and last and archive < last:
            self.archive_date.errors.append(
                gettext('The archive date must not be before the start and end dates.'))
            valid = False
        if not self.self_enroll.data and not self.manual_enroll.data:
            self.manual_enroll.errors.append(gettext('Choose at least one method of enrollment.'))
            valid = False
        return self.check_grading() and valid

    def check_grading(self) -> bool:
        """ Check the rules between the fields of the grading scheme: the weights of the components
        and the ones of the dimensions sum TOTAL_WEIGHT each, and the points of the levels never go
        down, with more than 0 in the top one. Errors go to the last field of their group, or to
        the level whose points go down, and only the fields without errors are compared """
        valid = True
        for names, message in ((COMPONENT_FIELDS, gettext('The weights of the grade must sum'
                ' %(total)d%%.', total=TOTAL_WEIGHT)),
                (DIMENSION_FIELDS, gettext('The weights of the dimensions must sum %(total)d%%.',
                    total=TOTAL_WEIGHT))):
            fields = [getattr(self, name) for name in names]
            if (not any(field.errors for field in fields)
                    and sum(field.data for field in fields) != TOTAL_WEIGHT):
                fields[-1].errors.append(message)
                valid = False
        levels = [getattr(self, name) for name in LEVEL_FIELDS]
        if not any(field.errors for field in levels):
            for lower, higher in zip(levels, levels[1:]):
                if higher.data < lower.data:
                    higher.errors.append(gettext('A level must not have fewer points than the'
                        ' level before it.'))
            # Points that never go down are all 0 when the top level has 0
            if not any(field.errors for field in levels) and levels[-1].data <= 0:
                levels[-1].errors.append(gettext('The top level must have more than 0 points.'))
            valid = valid and not any(field.errors for field in levels)
        return valid

    def grading_values(self) -> dict:
        """ Return the values of the fields of the grading scheme, by their names """
        return { name: getattr(self, name).data for name in GRADING_FIELDS }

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

    def store_in(self, section: CourseSection, number: int):
        """ Copy the valid fields to the section, with the given number, its password if the
        professor typed one or removed it, and its grading scheme. A locked form keeps the code of
        the section """
        values = { name: getattr(self, name).data for name in SECTION_FIELDS }
        values.update(year=self.year.data or NO_YEAR, campus_code=self.campus_code.code(),
            number=number)
        for name, value in values.items():
            if not (self.locked and name in SECTION_CODE_FIELDS):
                setattr(section, name, value)
        if section.duration == 'indefinite':
            section.weeks = None
        # A request without these fields (not sent by browsers) leaves them empty
        section.institution = (section.institution or '').strip()
        section.campus = (section.campus or '').strip()
        if self.new_password.data:
            section.set_password(self.new_password.data)
        elif self.remove_password.data:
            section.set_password(None)
        # Each section has its own scheme (CourseSection()), also the ones offered at once
        section.grading_scheme.update(self.grading_values())

class SectionController:
    """ Routes of the sections: offer a course in a new section, show and edit a section, update
    it, and enroll in it """

    @staticmethod
    def create(name: str):
        """ Show the form of a new section of the prepared course of the given name, and offer the
        course in that section, which shows the commit of the last pull of its repo """
        repo_course = SectionController.own_course(RepoCourse.find(name))
        if repo_course.hidden:
            flask.abort(404)
        form = SectionForm()
        if form.validate_on_submit():
            numbers = form.number.numbers()
            if CourseSection.count(repo_course.id) + len(numbers) > MAX_SECTIONS_PER_COURSE:
                flask.flash(gettext('The course %(name)s has too many sections.', name=name),
                    'error')
                return flask.redirect(flask.url_for('get_index'))
            sections = []
            for number in numbers:
                section = CourseSection(course_id=repo_course.id, commit=repo_course.commit)
                form.store_in(section, number)
                sections.append(section)
            taken = taken_numbers(sections[0], numbers)
            if taken:
                form.number.errors.append(ngettext('The course has another section with the'
                    ' number %(numbers)s in the same year, term, and campus code.',
                    'The course has other sections with the numbers %(numbers)s in the same'
                    ' year, term, and campus code.', len(taken), numbers=padded_numbers(taken)))
            elif (SectionController.prepare(repo_course, repo_course.commit)
                    and SectionController.save(form, sections)):
                for section in sections:
                    log_event('section_create', { 'section_id': section.id,
                        **section.values(), 'commit': section.commit }, course=name,
                        section_code=section_code(section))
                flask.flash(ngettext('Course %(name)s offered in section %(numbers)s.',
                    'Course %(name)s offered in sections %(numbers)s.', len(numbers), name=name,
                    numbers=padded_numbers(numbers)), 'success')
                return flask.redirect(flask.url_for('get_index', _anchor='taught_courses'))
        return SectionController.render(form, repo_course, None)

    @staticmethod
    def show(section_id: int):
        """ Show the page of a section of the logged professor, with the progress of its students
        and its form, and save the form """
        section = SectionController.own_section(section_id)
        form = SectionForm(obj=section, **section.grading_scheme.values())
        form.edit_one(bool(CourseSection.student_counts([section])))
        if form.validate_on_submit():
            old_values = section.values()
            form.store_in(section, form.number.numbers()[0])
            if SectionController.save(form):
                new_values = section.values()
                changes = { name: [old, new_values[name]]
                    for name, old in old_values.items() if old != new_values[name] }
                if form.new_password.data:
                    changes['password'] = [old_values['password'], True]
                if changes:
                    log_event('section_edit', { 'section_id': section.id, 'changes': changes },
                        course=section.course.name, section_code=section_code(section))
                flask.flash(gettext('Section %(number)s of %(name)s saved.',
                    number=section.padded_number(), name=section.course.name), 'success')
                return flask.redirect(flask.url_for('get_index', _anchor='taught_courses'))
        return SectionController.render(form, section.course, section)

    @staticmethod
    def update(section_id: int):
        """ Make the section show the last version of its course, the commit of the last pull of
        its repo, and release its old commit if no other section shows it. If the changes of
        the pages would affect the answers that its students gave to their questions, or they
        cannot be compared, the professor confirms it first (confirm=1 in the form). The page of
        the section sends return_to=section, so the professor goes back to it, and the home page
        sends nothing """
        section = SectionController.own_section(section_id)
        repo_course = section.course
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
                and (changes := section_changes(section)) != []):
            return SectionController.confirm_update(section, changes, to_page)
        elif SectionController.prepare(repo_course, new_commit):
            section.commit = new_commit
            db.session.commit()
            SectionController.release(repo_course, old_commit)
            log_event('section_update', { 'section_id': section.id,
                'commit': [old_commit, new_commit] }, course=repo_course.name,
                section_code=section_code(section))
            flask.flash(gettext('Section %(number)s of %(name)s updated.',
                number=section.padded_number(), name=repo_course.name), 'success')
        return flask.redirect(SectionController.back_url(section, to_page))

    @staticmethod
    def back_url(section: CourseSection, to_page: bool) -> str:
        """ Return where the professor goes after the update of the section, or its Cancel: the
        page of the section if to_page, or else their taught courses in the home page """
        if to_page:
            return flask.url_for('get_section', section_id=section.id)
        return flask.url_for('get_index', _anchor='taught_courses')

    @staticmethod
    def confirm_update(section: CourseSection, changes: list | None, to_page: bool):
        """ Ask the professor to confirm the update of the section, with the changes of its pages
        that would affect the answers of its students ([(page, [(code, params)])]), or None if
        they could not be compared. The form of the confirmation, and its Cancel, go back where
        the update came from (to_page) """
        return flask.render_template('section_update.html', it={
            'title': gettext('Update section %(number)s', number=section.padded_number()),
            'user': flask.session.get('user'),
            'section': section,
            'changes': None if changes is None else [(page, [warning_text(code, params)
                for code, params in page_changes]) for page, page_changes in changes],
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
        name = section.course.name
        password = flask.request.form.get('password', '')
        # Each section limits the attempts of each user, by their id, which is short
        key, address = f'section:{section.id}:{user_id}', flask.request.remote_addr
        enrolled = CourseSection.of_student(section.course_id, user_id) is not None
        if enrolled:
            flask.flash(gettext('You are enrolled in %(name)s already.', name=name), 'info')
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
        elif section.enroll(user_id):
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
    def own_course(repo_course: RepoCourse | None) -> RepoCourse:
        """ Return the course if it is in a repo of the logged professor, or else stop the request
        with 404 if it does not exist, or 403 """
        user_id = User.logged_id()
        if not user_id or not repo_course:
            flask.abort(404)
        if not has_role('professor') or not repo_course.owned_by(user_id):
            flask.abort(403)
        return repo_course

    @staticmethod
    def own_section(section_id: int) -> CourseSection:
        """ Return the section of the given id if its course is in a repo of the logged professor,
        or else stop the request with 404 or 403 """
        section = CourseSection.find(section_id)
        SectionController.own_course(section and section.course)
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
    def release(repo_course: RepoCourse, commit: str):
        """ Release the commit if no section of the repo shows it anymore, so a pull may drop it
        (CourseRepo.release_commit()). A failure is logged, and the clone keeps the commit """
        if CourseSection.shows_commit(repo_course.repo_id, commit):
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
        year, term, campus code, and number (e.g. a professor saved it meanwhile) """
        db.session.add_all(new_sections)
        try:
            db.session.commit()
            return True
        except IntegrityError:
            db.session.rollback()
            form.number.errors.append(gettext(
                'The course has another section with this number in the same year, term, and'
                ' campus code.'))
            return False

    @staticmethod
    def render(form: SectionForm, repo_course: RepoCourse, section: CourseSection | None):
        """ Show the form of a new section (section is None), or the page of the given one: the
        progress of its students in its activities and in its concepts, each one in a tab, and its
        form in another one, which is selected after the professor sent it (e.g. with errors) """
        if section is None:
            title = gettext('Offer %(name)s in a new section', name=repo_course.name)
        else:
            title = gettext('Section %(number)s of %(name)s', number=section.padded_number(),
                name=repo_course.name)
        return flask.render_template('section.html', it={
            'title': title,
            'user': flask.session.get('user'),
            'form': form,
            'course': repo_course,
            'section': section,
            'section_code': section_code(section) if section else None,
            # Weeks of each duration, so section.js estimates the end and archive dates
            'weeks': DURATION_WEEKS,
            # The tables of the activities and the concepts of the version of the course of the
            # section with the grades of its students (section_progress.py), None if that version
            # cannot be loaded
            'progress': section_progress(section) if section else None,
            # The tab of the page of a section that the server selects. The script of the page
            # selects the one of the URL instead, e.g. #settings from the Edit icon of the home page
            'selected_tab': 'settings' if form.is_submitted() else 'activities',
            'breadcrumbs': [{ 'href': flask.url_for('get_index'), 'text': repo_course.name }],
        })
