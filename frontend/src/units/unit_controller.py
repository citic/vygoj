""" Pages where administrators manage the academic units (units/academic_unit.py): the list of the
institutions, the page of an institution, with the tree of its units and the form of its calendar
(units/calendar_controller.py stores it), and the form of a unit, with the user who heads it. A
change of the heads changes who has the staff role. A unit is deleted with the ones
inside it, unless one of them offers sections. See "Academic units" in design/readme.adoc """

import collections

import flask
from flask_babel import format_date, gettext, ngettext
from sqlalchemy.exc import IntegrityError

from activity_log import log_event
from admin import with_role
from courses.course_section import unit_section_counts
from courses.section_calendar import next_holy_week
from db import db
from forms import choices
from units.academic_unit import (HEAD_ROLE, MAX_LEVELS, AcademicUnit, branch, lock_units,
    log_staff, unit_choices, unit_tree, unit_trees, update_staff)
from units.calendar_form import CalendarForm
from units.institution_calendar import MAX_BREAKS, InstitutionCalendar
from units.unit_form import UnitForm
from units.unit_logo import LOGO_SIDE, delete_logo, delete_unit_folders, store_logo
from users import User, require_admin

# Most users that the form of a unit suggests as its head, the professors and the staff by
# their full names. Any other user may be written
MAX_SUGGESTED_HEADS = 500

def suggested_heads() -> list:
    """ Return the users that the form of a unit suggests as its head """
    return db.session.scalars(db.select(User).where(User.status == 'active',
        db.or_(with_role('professor'), with_role(HEAD_ROLE))).order_by(
        db.func.lower(User.fullname), User.id).limit(MAX_SUGGESTED_HEADS)).all()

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
        rows, sections = unit_tree(institution), unit_section_counts()
        return flask.render_template('institution.html', it={
            'title': institution.full_name(),
            'user': flask.session.get('user'),
            'institution': institution,
            'rows': rows,
            'sections': sections,
            # How many units each one has inside it, which are deleted with it, and the units that
            # offer sections or contain one that does, which are not deleted
            'inside': collections.Counter(unit.id for row in rows for unit in row.unit.path()[:-1]),
            'offering': { unit.id for row in rows if sections.get(row.unit.id)
                for unit in row.unit.path() },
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
        if form.validate_on_submit() and form.check_room(parent):
            head, logo = UnitController.check_form(form, unit)
            if not form.errors:
                db.session.add(unit)
                if UnitController.store(form, unit, head, logo):
                    log_event('academic_unit', { 'action': 'add', 'unit_id': unit.id,
                        **unit.values() })
                    return UnitController.saved(unit)
        title = (gettext('New institution') if parent is None
            else gettext('New unit of %(unit)s', unit=parent.full_name()))
        return UnitController.render(form, title, parent, unit)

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
            head, logo = UnitController.check_form(form, unit)
            if not form.errors:
                old_values = unit.values()
                if UnitController.store(form, unit, head, logo):
                    changes = { name: [old, unit.values()[name]]
                        for name, old in old_values.items() if unit.values()[name] != old }
                    if changes:
                        log_event('academic_unit', { 'action': 'update', 'unit_id': unit.id,
                            'changes': changes })
                    return UnitController.saved(unit)
        return UnitController.render(form, unit.full_name(), unit.parent or unit, unit)

    @staticmethod
    def delete_unit(unit_id: int):
        """ Delete the unit of the given id with the ones inside it, unless one of them offers
        sections, and go back to its institution, or to the list of institutions if it was one """
        require_admin()
        lock_units()
        unit = UnitController.find_unit(unit_id)
        institution, name = unit.institution(), unit.full_name()
        page = (flask.url_for('get_institutions') if unit is institution
            else flask.url_for('get_institution', unit_id=institution.id))
        units = [row.unit for row in branch(unit_tree(institution), unit)]
        values = { unit.id: unit.values() for unit in units }
        heads = sorted({ unit.head for unit in units if unit.head }, key=lambda user: user.id)
        try:
            # In one statement, so no unit is left without the one that contains it
            db.session.execute(db.delete(AcademicUnit).where(AcademicUnit.id.in_(values)))
            changes = update_staff(heads)
            db.session.commit()
        except IntegrityError:
            # The foreign key of its sections, also of one offered meanwhile
            db.session.rollback()
            flask.flash(gettext('%(unit)s, or a unit inside it, offers sections, so it was not'
                ' deleted.', unit=name), 'error')
            return flask.redirect(page)
        delete_unit_folders(values)
        for deleted_id, fields in values.items():
            log_event('academic_unit', { 'action': 'delete', 'unit_id': deleted_id, **fields })
        log_staff(changes)
        inside = len(units) - 1
        flask.flash(ngettext('%(unit)s and the unit inside it deleted.',
            '%(unit)s and the %(num)d units inside it deleted.', inside, unit=name) if inside
            else gettext('%(unit)s deleted.', unit=name), 'warning')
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
    def check_form(form: UnitForm, unit: AcademicUnit) -> tuple:
        """ Check the rules of the fields that need the database, the settings, or the picture of
        the logo, adding their errors to the form. Return the head and the new logo (make_logo()),
        None without them """
        form.check_name(unit)
        return form.read_head(), form.read_logo(unit)

    @staticmethod
    def store(form: UnitForm, unit: AcademicUnit, head: User | None, logo: bytes | None) -> bool:
        """ Store the unit with the data of the valid form, and give or take the staff role to its
        heads before and after the change. Return False, with an error in the form, if the head
        was deleted meanwhile, or if the logo cannot be written """
        heads = sorted({ user for user in (unit.head, head) if user is not None },
            key=lambda user: user.id)
        unit.name, unit.acronym = form.name.data, form.acronym.data
        if 'parent_id' in form:
            unit.parent_id = form.parent_id.data
        unit.head, unit.website = head, form.website.data
        old_guid = unit.logo_guid
        try:
            # A new unit gets its id, which names the folder of its logo
            db.session.flush()
            if logo:
                unit.logo_url, unit.logo_guid = None, store_logo(unit.id, logo)
            elif form.logo_url.data or form.remove_logo.data or not old_guid:
                unit.logo_url, unit.logo_guid = form.logo_url.data, None
        except IntegrityError:
            db.session.rollback()
            form.head.errors.append(gettext('No user has this username nor email.'))
            return False
        except OSError:
            db.session.rollback()
            flask.current_app.logger.exception('could not store the logo of a unit')
            form.logo.errors.append(gettext('The logo could not be saved. Try again later.'))
            return False
        changes = update_staff(heads)
        db.session.commit()
        # The file that the database no longer names
        if old_guid != unit.logo_guid:
            delete_logo(unit.id, old_guid)
        log_staff(changes)
        return True

    @staticmethod
    def saved(unit: AcademicUnit):
        """ Tell that the unit was saved, and go to its row in the page of its institution """
        flask.flash(gettext('%(unit)s saved.', unit=unit.full_name()), 'success')
        return flask.redirect(flask.url_for('get_institution', unit_id=unit.institution().id,
            _anchor=f'unit_{unit.id}'))

    @staticmethod
    def render(form: UnitForm, title: str, place: AcademicUnit | None, unit: AcademicUnit):
        """ Show the form of the unit with the given title. place is a unit of its institution, or
        None for a new institution """
        institution = place and place.institution()
        breadcrumbs = [UnitController.institutions_link()]
        if institution is not None:
            breadcrumbs.append(UnitController.institution_link(institution))
        return flask.render_template('academic_unit.html', it={
            'title': title,
            'user': flask.session.get('user'),
            'form': form,
            # The current logo, none for a new unit
            'unit': unit,
            'media_hosts': flask.current_app.config['MEDIA_HOSTS'],
            'logo_side': LOGO_SIDE,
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
