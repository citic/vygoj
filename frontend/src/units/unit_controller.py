""" Pages where administrators manage the academic units (units/academic_unit.py): the list of the
institutions, the page of an institution, with the tree of its units and the form of its calendar
(units/calendar_controller.py stores it), and the form of a unit, with the user who heads it. A
change of the heads changes who has the director role. A unit is deleted only when it has no units
inside it nor offers sections. See "Academic units" in design/readme.adoc """

import flask
import flask_wtf
import wtforms
from flask_babel import format_date, gettext, lazy_gettext
from sqlalchemy.exc import IntegrityError
from wtforms import validators

from activity_log import log_event
from admin import with_role
from courses.course_section import unit_section_counts
from courses.section_calendar import next_holy_week
from db import db
from forms import choices, none_if_empty, strip
from units.academic_unit import (HEAD_ROLE, MAX_ACRONYM_LENGTH, MAX_LEVELS, MAX_NAME_LENGTH,
    MAX_UNITS, AcademicUnit, branch, lock_units, log_directors, unit_choices, unit_tree,
    unit_trees, update_directors)
from units.calendar_form import CalendarForm
from units.institution_calendar import MAX_BREAKS, InstitutionCalendar
from users import MAX_USERNAME_LENGTH, User, require_admin

# Most users that the form of a unit suggests as its head, the professors and the directors by
# their full names. Any other user may be written
MAX_SUGGESTED_HEADS = 500

def find_head(text: str) -> User | None:
    """ Return the user of the given username, or else of the given email, or None """
    user = db.session.scalar(db.select(User).filter_by(username=text))
    return user or db.session.scalar(db.select(User).where(db.func.lower(User.email) ==
        text.lower()))

def suggested_heads() -> list:
    """ Return the users that the form of a unit suggests as its head """
    return db.session.scalars(db.select(User).where(User.status == 'active',
        db.or_(with_role('professor'), with_role(HEAD_ROLE))).order_by(
        db.func.lower(User.fullname), User.id).limit(MAX_SUGGESTED_HEADS)).all()

class UnitForm(flask_wtf.FlaskForm):
    """ The data of a unit that administrators fill. Sizes are the ones of the columns """
    name = wtforms.StringField(lazy_gettext('Name'), filters=[strip],
        validators=[validators.DataRequired(), validators.Length(max=MAX_NAME_LENGTH)])
    acronym = wtforms.StringField(lazy_gettext('Acronym'), filters=[strip, none_if_empty],
        validators=[validators.Optional(), validators.Length(max=MAX_ACRONYM_LENGTH)])
    # Where the unit is. Only in the form of a unit that exists and is not an institution
    parent_id = wtforms.SelectField(lazy_gettext('Inside'), coerce=int, choices=[])
    # The username or the email of a user, not a list: there may be thousands of them
    head = wtforms.StringField(lazy_gettext('Head'), filters=[strip],
        validators=[validators.Length(max=MAX_USERNAME_LENGTH)])
    save = wtforms.SubmitField(lazy_gettext('Save'))

class UnitController:
    """ Lets administrators see the institutions and their units, and add, change, and delete
    them """

    @staticmethod
    def get_institutions():
        """ Show the list of institutions, with their heads and how many units and sections they
        have """
        require_admin()
        sections = unit_section_counts()
        return flask.render_template('institutions.html', it={
            'title': gettext('Institutions'),
            'user': flask.session.get('user'),
            'institutions': [{ 'unit': rows[0].unit, 'units': len(rows) - 1,
                'sections': sum(sections.get(row.unit.id, 0) for row in rows) }
                for rows in unit_trees()],
        })

    @staticmethod
    def get_institution(unit_id: int):
        """ Show the institution of the given id """
        require_admin()
        institution = UnitController.find_institution(unit_id)
        return UnitController.show_institution(institution,
            CalendarForm.of_calendar(InstitutionCalendar.of_unit(institution)))

    @staticmethod
    def show_institution(institution: AcademicUnit, calendar_form: CalendarForm):
        """ Show the page of the institution, with the tree of its units, their heads, and how many
        sections each one offers, and the given form of its calendar """
        rows = unit_tree(institution)
        return flask.render_template('institution.html', it={
            'title': institution.full_name(),
            'user': flask.session.get('user'),
            'institution': institution,
            'rows': rows,
            'sections': unit_section_counts(),
            # The units with units inside them, which cannot be deleted
            'parents': { row.unit.parent_id for row in rows },
            # The last level takes no units inside it
            'max_level': MAX_LEVELS - 1,
            'calendar_form': calendar_form,
            'max_breaks': MAX_BREAKS,
            # The next Holy Week, in the language of the page
            'holy_week': [format_date(day, 'medium') for day in next_holy_week()],
            'breadcrumbs': [UnitController.institutions_link()],
        })

    @staticmethod
    def add_unit(parent_id: int = None):
        """ Show the form of a new unit inside the one of the given id, or of a new institution
        without it, and store it """
        require_admin()
        if flask.request.method == 'POST':
            lock_units()
        parent = None if parent_id is None else UnitController.find_unit(parent_id)
        form = UnitForm()
        # The parent of a new unit is the one of the URL
        del form.parent_id
        unit = AcademicUnit(parent_id=parent and parent.id)
        if form.validate_on_submit() and UnitController.check_room(form, parent):
            head = UnitController.check_form(form, unit)
            if not form.errors:
                db.session.add(unit)
                if UnitController.store(form, unit, head, [head] if head else []):
                    log_event('academic_unit', { 'action': 'add', 'unit_id': unit.id,
                        **unit.values() })
                    return UnitController.saved(unit)
        title = (gettext('New institution') if parent is None
            else gettext('New unit of %(unit)s', unit=parent.full_name()))
        return UnitController.render(form, title, parent)

    @staticmethod
    def edit_unit(unit_id: int):
        """ Show the form of the unit of the given id, and store its changes """
        require_admin()
        if flask.request.method == 'POST':
            lock_units()
        unit = UnitController.find_unit(unit_id)
        # Not from the unit itself, whose head is a user and not their username
        form = UnitForm(data=unit.values())
        if unit.parent_id is None:
            del form.parent_id
        else:
            form.parent_id.choices = choices(unit_choices(UnitController.possible_parents(unit)))
        if form.validate_on_submit():
            head = UnitController.check_form(form, unit)
            if not form.errors:
                old_values, old_head = unit.values(), unit.head
                heads = sorted({ user for user in (old_head, head) if user is not None },
                    key=lambda user: user.id)
                if UnitController.store(form, unit, head, heads):
                    changes = { name: [old, unit.values()[name]]
                        for name, old in old_values.items() if unit.values()[name] != old }
                    if changes:
                        log_event('academic_unit', { 'action': 'update', 'unit_id': unit.id,
                            'changes': changes })
                    return UnitController.saved(unit)
        return UnitController.render(form, unit.full_name(), unit.parent or unit)

    @staticmethod
    def delete_unit(unit_id: int):
        """ Delete the unit of the given id, unless it has units inside it or offers sections,
        and go back to its institution, or to the list of institutions if it was one """
        require_admin()
        lock_units()
        unit = UnitController.find_unit(unit_id)
        institution, head = unit.institution(), unit.head
        page = (flask.url_for('get_institutions') if unit is institution
            else flask.url_for('get_institution', unit_id=institution.id))
        values, name = unit.values(), unit.full_name()
        try:
            db.session.delete(unit)
            db.session.flush()
            changes = update_directors([head] if head else [])
            db.session.commit()
        except IntegrityError:
            # The foreign keys of its units and sections, also of one offered meanwhile
            db.session.rollback()
            flask.flash(gettext('%(unit)s has units inside it or offers sections, so it was not'
                ' deleted.', unit=name), 'error')
            return flask.redirect(page)
        log_event('academic_unit', { 'action': 'delete', 'unit_id': unit_id, **values })
        log_directors(changes)
        flask.flash(gettext('%(unit)s deleted.', unit=name), 'warning')
        return flask.redirect(page)

    @staticmethod
    def find_unit(unit_id: int) -> AcademicUnit:
        """ Return the unit of the given id, or stop the request with 404 if it does not exist """
        unit = AcademicUnit.find(unit_id)
        if unit is None:
            flask.abort(404)
        return unit

    @staticmethod
    def find_institution(unit_id: int) -> AcademicUnit:
        """ Return the institution of the given id, or stop the request with 404 if there is none,
        e.g. for a unit inside another one """
        unit = UnitController.find_unit(unit_id)
        if unit.parent_id is not None:
            flask.abort(404)
        return unit

    @staticmethod
    def possible_parents(unit: AcademicUnit) -> list:
        """ Return the rows of the units of the institution of the given one where it may be: not
        itself nor the ones inside it, nor where its tree would go beyond MAX_LEVELS """
        rows = unit_tree(unit.institution())
        moved = branch(rows, unit)
        inside = { row.unit.id for row in moved }
        height = max(row.level for row in moved) - moved[0].level
        return [row for row in rows if row.unit.id not in inside
            and row.level + 1 + height < MAX_LEVELS]

    @staticmethod
    def check_room(form: UnitForm, parent: AcademicUnit | None) -> bool:
        """ Return whether the institution of the parent may have a new unit there, or else add the
        error to the form. A new institution always may """
        if parent is None:
            return True
        if len(parent.path()) >= MAX_LEVELS:
            form.name.errors.append(gettext('The units of an institution have at most %(levels)d'
                ' levels.', levels=MAX_LEVELS))
            return False
        if len(unit_tree(parent.institution())) >= MAX_UNITS:
            form.name.errors.append(gettext('An institution has at most %(count)d units.',
                count=MAX_UNITS))
            return False
        return True

    @staticmethod
    def check_form(form: UnitForm, unit: AcademicUnit) -> User | None:
        """ Check the rules that need the database, adding their errors to the form: no other unit
        of the parent has the name, and the head exists. Return the head, or None """
        parent_id = form.parent_id.data if 'parent_id' in form else unit.parent_id
        same_name = db.select(AcademicUnit.id).where(AcademicUnit.parent_id.is_(None)
            if parent_id is None else AcademicUnit.parent_id == parent_id,
            db.func.lower(AcademicUnit.name) == db.func.lower(form.name.data))
        if unit.id is not None:
            same_name = same_name.where(AcademicUnit.id != unit.id)
        if db.session.scalar(same_name.limit(1)) is not None:
            form.name.errors.append(gettext('Another institution has this name.')
                if parent_id is None else gettext('Another unit has this name in the same place.'))
        head = find_head(form.head.data) if form.head.data else None
        if form.head.data and head is None:
            form.head.errors.append(gettext('No user has this username nor email.'))
        return head

    @staticmethod
    def store(form: UnitForm, unit: AcademicUnit, head: User | None, heads: list) -> bool:
        """ Store the unit with the data of the valid form, and give or take the director role to
        the given users, its heads before and after the change. Return False, with an error in the
        form, if the head was deleted meanwhile """
        unit.name, unit.acronym = form.name.data, form.acronym.data
        if 'parent_id' in form:
            unit.parent_id = form.parent_id.data
        unit.head = head
        try:
            db.session.flush()
            changes = update_directors(heads)
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            form.head.errors.append(gettext('No user has this username nor email.'))
            return False
        log_directors(changes)
        return True

    @staticmethod
    def saved(unit: AcademicUnit):
        """ Tell that the unit was saved, and go to its row in the page of its institution """
        flask.flash(gettext('%(unit)s saved.', unit=unit.full_name()), 'success')
        return flask.redirect(flask.url_for('get_institution', unit_id=unit.institution().id,
            _anchor=f'unit_{unit.id}'))

    @staticmethod
    def render(form: UnitForm, title: str, place: AcademicUnit | None):
        """ Show the form of a unit with the given title. place is a unit of its institution, or
        None for a new institution """
        institution = place and place.institution()
        breadcrumbs = [UnitController.institutions_link()]
        if institution is not None:
            breadcrumbs.append(UnitController.institution_link(institution))
        return flask.render_template('academic_unit.html', it={
            'title': title,
            'user': flask.session.get('user'),
            'form': form,
            'suggested_heads': suggested_heads(),
            'breadcrumbs': breadcrumbs,
            'back_url': breadcrumbs[-1]['href'],
        })

    @staticmethod
    def institutions_link() -> dict:
        """ Return the breadcrumb of the list of institutions """
        return { 'href': flask.url_for('get_institutions'), 'text': gettext('Institutions') }

    @staticmethod
    def institution_link(institution: AcademicUnit) -> dict:
        """ Return the breadcrumb of the page of the institution """
        return { 'href': flask.url_for('get_institution', unit_id=institution.id),
            'text': institution.short_name() }
