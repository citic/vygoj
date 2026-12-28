""" Administration of the users: administrators see the users in /admin/users with the disk that
they take, edit their data and roles, and suspend, activate, or delete them. Administrators
cannot remove their own administrator role nor change their status, so there is always an
administrator, and nobody locks themselves out. They also add users from a CSV or TSV file. The
first administrator, and one who lost their password, are created in the server
(manage.py admin) """
import csv
import io
import os
import re
import shutil

import flask
import flask_wtf
from flask_babel import gettext, lazy_gettext
import wtforms
from wtforms import validators
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload
from werkzeug.security import generate_password_hash

from db import db
from activity_log import log_event
from avatars import delete_avatar
from courses.course_section import (CourseSection, offered_with_repos_of, section_code,
    sections_of_others)
from courses.repo_course import reported_names
from courses.rubric import remove_unused_items
from courses.scheme_tree import remove_unused
from data_table import Column, DataTable, choice_match, request_params, text_match
from forms import choices
from repos.disk_space import DiskReport
from repos.git_repo import user_folder
from repos.professor_repo import ProfessorRepo
from resumes.resume import Resume
from sso import STATUSES, SsoProvider, UserIdentity
from table_file import DELIMITERS, read_table_file
from units.academic_unit import HEAD_ROLE, AcademicUnit, is_head, lock_units
from users import (EMAIL_PATTERN, FONTS, LANGUAGES, MAX_FULLNAME_LENGTH, MAX_PASSWORD_LENGTH,
    MAX_USERNAME_LENGTH, ROLES, USER_STATUSES, User, require_admin, sorted_roles)

# Most users in the file that administrators import. Hashing a password takes about 70 ms, so a file
# is imported long before the 30 seconds that gunicorn gives to a request
MAX_IMPORT_ROWS = 200
# Columns that a file of users may have, with the values that each one accepts, or the size of its
# column for texts. username and email are required. A file cannot make administrators, whose
# passwords must not be easy to guess (manage.py admin): they are named in the form of a user, nor
# administrative staff, who head an academic unit (units/academic_unit.py)
IMPORT_COLUMNS = {
    'username': MAX_USERNAME_LENGTH, 'email': 128, 'fullname': MAX_FULLNAME_LENGTH,
    'password': MAX_PASSWORD_LENGTH,
    'role': { role for role in ROLES if role not in ('admin', HEAD_ROLE) },
    'status': USER_STATUSES, 'language': LANGUAGES, 'font': FONTS,
}

def with_role(role: str):
    """ Return the SQL condition of the users who have the role """
    return db.literal(role) == db.any_(User.roles)

# Bytes of the clones of the professor repos of each user, or None if none was measured.
# PostgreSQL sums big integers as numeric, so the sum is cast back to an integer
REPOS_SIZE = db.cast(db.select(db.func.sum(ProfessorRepo.repo_size))
    .where(ProfessorRepo.user_id == User.id).scalar_subquery(), db.BigInteger)
# Bytes that each user takes on the disk: their student repo and their professor repos. Users not
# measured yet sort as empty
DISK_SIZE = db.func.coalesce(User.student_repo_size, 0) + db.func.coalesce(REPOS_SIZE, 0)
# Steps of the color of the disk of users, from 0 (empty, blue) to DISK_LEVELS (at its limit or
# beyond, red), in admin.css. Templates have no style attributes, so the color has steps
DISK_LEVELS = 10

# Columns of the table of users that are searched or sorted (data_table.py). Users are sorted by
# their highest role, so the ones of each role are together. A user may have several providers, so
# that column is searched, but not sorted, and the disk is sorted, but not searched. A number of
# more than 9 digits is not an id, and only decimal digits make a number: isdigit() is also true
# for '²', which int() rejects
USER_COLUMNS = [
    Column('id', '#', User.id,
        lambda text: User.id == int(text) if text.isdecimal() and len(text) < 10 else db.false()),
    Column('username', lazy_gettext('Username'), User.username, text_match(User.username)),
    Column('fullname', lazy_gettext('Full name'), User.fullname, text_match(User.fullname)),
    Column('email', lazy_gettext('Email'), User.email, text_match(User.email)),
    Column('roles', lazy_gettext('Roles'),
        db.case(*((with_role(role), rank) for rank, role in reversed(list(enumerate(ROLES))))),
        choice_match(ROLES, lambda roles: db.or_(*map(with_role, roles)))),
    Column('sso', lazy_gettext('SSO'), None,
        lambda text: User.identities.any(text_match(UserIdentity.provider)(text))),
    Column('status', lazy_gettext('Status'), User.status,
        choice_match(USER_STATUSES, User.status.in_)),
    Column('disk', lazy_gettext('Disk'), DISK_SIZE),
]

# States of a user that the form offers: deleting a user from the form is the same as from the
# table of users
FORM_STATUSES = { **USER_STATUSES, 'deleted': lazy_gettext('Deleted') }

class UserAdminForm(flask_wtf.FlaskForm):
    """ Lets administrators change the data, roles, and status of a user. Sizes are the ones of the
    columns. The username is not changed, because it identifies the user in the activity log """
    fullname = wtforms.StringField(lazy_gettext('Full name'),
        validators=[validators.DataRequired(), validators.Length(max=128)])
    email = wtforms.EmailField(lazy_gettext('Email'), validators=[validators.Optional(),
        validators.Length(max=128), validators.Regexp(EMAIL_PATTERN,
            message=lazy_gettext('Write a valid email, or leave it empty'))])
    # Checkboxes of the roles and radio buttons of the status. Both reject values that are not in
    # their choices, and edit_user() limits the statuses
    roles = wtforms.SelectMultipleField(lazy_gettext('Roles'), choices=choices(ROLES.items()),
        widget=wtforms.widgets.ListWidget(), option_widget=wtforms.widgets.CheckboxInput())
    status = wtforms.RadioField(lazy_gettext('Status'), choices=[])
    # Administrators remove a photo that is not appropriate, but never choose one
    remove_avatar = wtforms.BooleanField(lazy_gettext('Remove the photo'))
    # They hide a shared résumé too, but never change what its user wrote
    hides_resume = wtforms.BooleanField(lazy_gettext('Hide the résumé from everybody'))
    save = wtforms.SubmitField(lazy_gettext('Save'))

class DiskUsage:
    """ The disk that a user takes, and how much of the limit of their role it is: the size limit
    of a professor repo for professors, and the one of a student repo for the rest. Those limits
    are per repo, so professors with several repos may take more than 100% """

    def __init__(self, size: int, roles: list):
        # Bytes of the student repo and the professor repos of the user
        self.size = size
        # Bytes of the limit of the user, which makes 100%
        self.limit = flask.current_app.config['PROFESSOR_REPO_MAX_SIZE' if 'professor' in roles
            else 'STUDENT_REPO_MAX_SIZE']
        self.percent = round(100 * size / self.limit)
        # Step of its color, from 0 to DISK_LEVELS
        self.level = min(DISK_LEVELS, size * DISK_LEVELS // self.limit)

def disk_usage(users: list) -> dict:
    """ Return the disk that the given users take, as {id: DiskUsage}, without the users whose
    repos were never measured """
    roles = { user.id: user.roles for user in users }
    sizes = db.session.execute(db.select(User.id, User.student_repo_size, REPOS_SIZE)
        .where(User.id.in_(roles))).all()
    return { user_id: DiskUsage((student_size or 0) + (repos_size or 0), roles[user_id])
        for user_id, student_size, repos_size in sizes
        if student_size is not None or repos_size is not None }

def is_self(db_user: User) -> bool:
    """ True if the given user is the logged administrator """
    user = flask.session.get('user') or {}
    return db_user.username == user.get('email')

class UserAdminController:
    """ Lets administrators see the users and change, suspend, activate, or delete them """

    @staticmethod
    def get_users(report: list = None):
        """ Show the page of users: the single sign-on providers, the page of users that the
        search, sort, and page of the URL ask for, the newest first by default, with the disk that
        each one takes, and the report of the last import, if any """
        require_admin()
        providers = db.session.scalars(db.select(SsoProvider).order_by(SsoProvider.name)).all()
        users = DataTable(db.select(User).options(selectinload(User.identities)), USER_COLUMNS,
            'get_users_admin', '-id')
        return flask.render_template('users_admin.html', it={
            'title': gettext('Users'),
            'user': flask.session.get('user'),
            'providers': providers,
            'statuses': STATUSES,
            'users': users,
            'disk': disk_usage(users.rows),
            # The student repos near full and the free space of the disk, which the page warns
            # about
            'disk_report': DiskReport(),
            # The search, sort, and page of the users, which the actions on a user keep
            'params': request_params(),
            'roles': ROLES,
            'user_statuses': USER_STATUSES,
            'report': report,
        })

    @staticmethod
    def import_users():
        """ Add the users of the CSV or TSV file sent by the administrator, and show the page of
        users with what happened to each row: imported, rejected with its reason, or skipped
        because the user exists. The file is untrusted: each value is checked """
        require_admin()
        try:
            text = read_table_file(flask.request.files.get('users'))
            # The separator of the names of the columns
            dialect = csv.Sniffer().sniff(text.partition('\n')[0], DELIMITERS)
            rows = csv.DictReader(io.StringIO(text), delimiter=dialect.delimiter,
                skipinitialspace=True)
            columns = set(rows.fieldnames or [])
            if not {'username', 'email'} <= columns or columns - IMPORT_COLUMNS.keys():
                raise ValueError
            return UserAdminController.get_users(UserAdminController.add_users(rows))
        except IntegrityError:
            # Another request added some of the users meanwhile, e.g. a double click, so this one
            # added none
            db.session.rollback()
            flask.flash(gettext('Another request added some of these users at the same time. '
                'Import the file again to see what happened to each row.'), 'error')
            return UserAdminController.get_users()
        except (ValueError, csv.Error):
            flask.flash(gettext('The file must be a CSV or TSV file in UTF-8 of up to 1 MiB and '
                '%(rows)d users, with the columns username and email, and optionally %(columns)s.',
                rows=MAX_IMPORT_ROWS, columns=', '.join(list(IMPORT_COLUMNS)[2:])), 'error')
            return UserAdminController.get_users()

    @staticmethod
    def add_users(rows) -> list:
        """ Add the users of the rows that are valid and new, and return the report of each row as
        (line, username, result, reason), with result imported, rejected, or skipped """
        report, new_users, seen = [], [], set()
        # The users of the database, to check each row without a query
        users = db.session.execute(db.select(User.username, User.email)).all()
        usernames = { username for username, _ in users }
        owners = { email.lower(): username for username, email in users if email }
        for row in rows:
            if len(report) == MAX_IMPORT_ROWS:
                db.session.rollback()
                raise ValueError
            values = { column: value.strip() for column, value in row.items()
                if column in IMPORT_COLUMNS and isinstance(value, str) and value.strip() }
            # Emails are compared in lowercase, as the form of a user and single sign-on do
            values['email'] = values.get('email', '').lower()
            username, email = values.get('username', ''), values['email']
            reason = UserAdminController.check_row(values, seen)
            seen |= { username, email }
            if not reason and owners.get(email, username) != username:
                reason = gettext('the email belongs to the user %(username)s',
                    username=owners[email])
            if reason or username in usernames:
                # The number of the last line of the row, also after empty lines
                report.append((rows.line_num, username, 'rejected' if reason else 'skipped',
                    reason))
                continue
            password = values.pop('password', None)
            # A file gives one role per user, which becomes their list of roles
            roles = [values.pop('role', 'student')]
            db.session.add(User(**{ 'fullname': username, **values, 'roles': roles,
                'password_hash': password and generate_password_hash(password) }))
            new_users.append((username, roles))
            report.append((rows.line_num, username, 'imported', ''))
        db.session.commit()
        # Logged after the commit, so the log has only the users that the database has
        for username, roles in new_users:
            log_event('user_create', { 'source': 'import' }, user=username, role=roles)
        return report

    @staticmethod
    def check_row(values: dict, seen: set) -> str:
        """ Return why the values of a row of a file of users are not valid, or an empty string.
        seen has the usernames and emails of the rows before it """
        if not values.get('username') or not re.match(EMAIL_PATTERN, values['email']):
            return gettext('it needs a username and a valid email')
        if values['username'] in seen or values['email'] in seen:
            return gettext('the username or the email is repeated in the file')
        for column, rule in IMPORT_COLUMNS.items():
            value = values.get(column)
            if value and (len(value) > rule if isinstance(rule, int) else value not in rule):
                return gettext('invalid %(column)s', column=column)
        return ''

    @staticmethod
    def edit_user(user_id: int):
        """ Show the form of the user of the given id, and save it """
        require_admin()
        if flask.request.method == 'POST':
            # Another request that makes the user the head of a unit, or stops it, waits, so none
            # of them stores the roles that the other one changed
            lock_units()
        db_user = UserAdminController.find_user(user_id)
        resume = Resume.of_user(db_user.id)
        form = UserAdminForm(obj=db_user, hides_resume=resume.hidden)
        # Administrators keep their own administrator role and status, so they cannot lock
        # themselves out. Its checkbox is disabled, so browsers do not send it
        if is_self(db_user):
            form.roles.data = sorted_roles({ *form.roles.data, 'admin' })
            form.status.choices = choices([(db_user.status, FORM_STATUSES[db_user.status])])
        else:
            form.status.choices = choices(FORM_STATUSES.items())
        # The staff role comes from the academic units that the user heads, whatever the form
        # sends. Its checkbox is disabled too
        form.roles.data = [role for role in form.roles.data if role != HEAD_ROLE]
        if is_head(db_user.id):
            form.roles.data.append(HEAD_ROLE)
        if form.validate_on_submit() and UserAdminController.check_form(form, db_user):
            if form.status.data == 'deleted':
                return UserAdminController.delete(db_user)
            return UserAdminController.save_user(form, db_user)
        return flask.render_template('user_admin.html', it={
            # The number and username identify the user and cannot change, so they are the title
            'title': gettext('User %(id)d: %(username)s', id=db_user.id, username=db_user.username),
            'user': flask.session.get('user'),
            'form': form,
            'edited_user': db_user,
            'is_self': is_self(db_user),
            # Whether the user shares their résumé, and with whom
            'resume': resume,
            'head_role': HEAD_ROLE,
            # The academic units that the user heads, which give them the staff role
            'headed_units': db.session.scalars(db.select(AcademicUnit)
                .where(AcademicUnit.head_id == db_user.id)
                .order_by(db.func.lower(AcademicUnit.name))).all(),
            'breadcrumbs': [{ 'href': flask.url_for('get_users_admin', **request_params()),
                'text': gettext('Users') }],
        })

    @staticmethod
    def check_form(form: UserAdminForm, db_user: User) -> bool:
        """ Check the rules that need the database, adding their errors to the form. True if the
        form is valid """
        email = (form.email.data or '').strip()
        if email and db.session.scalar(db.select(User.id).filter(User.id != db_user.id,
                db.func.lower(User.email) == email.lower())):
            form.email.errors.append(gettext('Another user has this email'))
        return not form.email.errors

    @staticmethod
    def save_user(form: UserAdminForm, db_user: User):
        """ Store the data of the valid form in the given user, remove their photo and hide their
        résumé if the form asks for it, and log the values that changed """
        values = {
            'fullname': form.fullname.data.strip(),
            # In lowercase, as the import of users and single sign-on store them
            'email': (form.email.data or '').strip().lower() or None,
            # Users without roles are students
            'roles': sorted_roles(form.roles.data) or ['student'],
        }
        changes = {name: [getattr(db_user, name), value] for name, value in values.items()
            if getattr(db_user, name) != value}
        for name, (_, value) in changes.items():
            setattr(db_user, name, value)
        old_avatar = (User.set_avatar(db_user.username, None)[1] if form.remove_avatar.data
            else None)
        # Who does not share their résumé has nothing to hide, and the form does not have the box
        resume = Resume.of_user(db_user.id)
        if (resume.is_shared() or resume.hidden) and resume.hidden != form.hides_resume.data:
            changes['resume_hidden'] = [resume.hidden, form.hides_resume.data]
            resume.hidden = form.hides_resume.data
        db.session.commit()
        if old_avatar:
            delete_avatar(db_user.username, old_avatar)
            # Whether the user had a photo, before and after, never its guid
            changes['avatar'] = [True, False]
        if changes:
            log_event('user_update', { 'username': db_user.username, 'changes': changes })
        if form.status.data != db_user.status:
            UserAdminController.change_status(db_user, form.status.data)
        flask.flash(gettext('User %(username)s saved.', username=db_user.username), 'success')
        return flask.redirect(flask.url_for('get_users_admin', **request_params()))

    @staticmethod
    def set_status(user_id: int, status: str):
        """ Suspend or activate the user of the given id, from the table of users """
        require_admin()
        db_user = UserAdminController.find_user(user_id, changeable=True)
        if db_user.status != status:
            UserAdminController.change_status(db_user, status)
        message = (gettext('User %(username)s suspended.', username=db_user.username)
            if status == 'suspended'
            else gettext('User %(username)s activated.', username=db_user.username))
        flask.flash(message, 'warning' if status == 'suspended' else 'success')
        return flask.redirect(flask.url_for('get_users_admin', **request_params()))

    @staticmethod
    def change_status(db_user: User, status: str):
        """ Store the given status of the user, and log it. Suspended users cannot log in, and the
        ones that were logged in are logged out at their next request (refresh_session) """
        db_user.status = status
        db.session.commit()
        log_event('user_suspend' if status == 'suspended' else 'user_activate',
            { 'username': db_user.username })

    @staticmethod
    def delete_user(user_id: int):
        """ Remove the user of the given id, from the table of users """
        require_admin()
        return UserAdminController.delete(UserAdminController.find_user(user_id, changeable=True))

    @staticmethod
    def delete(db_user: User):
        """ Remove the given user and their data from the database: identities of single sign-on,
        progress, runs, enrollments, and professor repos with their courses and the enrollments in
        them, which the database deletes in cascade, and their folder in DATA_FOLDER with their
        student repo and the clones of their professor repos. The activity log keeps what they
        did. The number of the user is never given again. Nothing is deleted if other professors
        teach with the courses of the user, since their sections would be deleted too """
        username, folder = db_user.username, user_folder(db_user.username)
        others = sections_of_others(db_user.id)
        if others:
            flask.flash(gettext('User %(username)s was not deleted, because their courses have'
                ' sections of other professors, which would be deleted too: %(sections)s. Suspend'
                ' the user instead.', username=username, sections=reported_names(
                    [f'{section.course_name} {section_code(section)}' for section in others])),
                'error')
            return flask.redirect(flask.url_for('get_users_admin', **request_params()))
        # The units keep the sections of their offers, with their students, for other professors
        for section in offered_with_repos_of(db_user.id):
            section.course = section.commit = None
        for section in CourseSection.taught_by(db_user.id):
            if (section.offer_id is None and section.professor_ids == [db_user.id]
                    and not section.course.owned_by(db_user.id)):
                # No unit assigns professors to the section
                section.professor_ids = [section.course.repo.user_id]
        # The database deletes the rows of the user, and the sections with their repos
        db.session.delete(db_user)
        db.session.flush()
        db.session.expire_all()
        remove_unused()
        remove_unused_items()
        db.session.commit()
        # After the commit, so the folder is kept if the database did not delete the user. Only
        # backups recover it
        if os.path.isdir(folder):
            try:
                shutil.rmtree(folder)
            except OSError:
                flask.current_app.logger.exception('could not delete the folder of %s', username)
        log_event('user_delete', { 'username': username })
        flask.flash(gettext('User %(username)s deleted.', username=username), 'warning')
        return flask.redirect(flask.url_for('get_users_admin', **request_params()))

    @staticmethod
    def find_user(user_id: int, changeable: bool = False) -> User:
        """ Return the user of the given id, or stop the request with 404 if it does not exist. If
        changeable, the logged administrator is rejected with 403, because nobody suspends nor
        deletes themselves """
        db_user = User.find(user_id)
        if not db_user:
            flask.abort(404)
        if changeable and is_self(db_user):
            flask.abort(403)
        return db_user
