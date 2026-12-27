""" Pages where administrators manage the academic units (units/academic_unit.py), and the heads of
the units the ones inside theirs (units/unit_access.py): the list of the institutions, the page of
an institution, with the tree of its units and the form of its calendar, only for administrators
(units/calendar_controller.py stores it), and the page of a unit, with its form, which has the
user who heads it, the degrees that it offers (degrees/degree_controller.py changes them), and its
professors (units/professor_controller.py). A change of the heads changes who has the staff role. A
unit is deleted with the ones inside it, unless one of them offers sections or degrees, or has
professors. See "Academic units" in design/readme.adoc """

import collections

import flask
from flask_babel import format_date, gettext, ngettext
from sqlalchemy.exc import IntegrityError

from activity_log import log_event
from courses.course_section import unit_section_counts
from courses.section_calendar import next_holy_week
from db import db
from forms import choices
from degrees.curriculum import Curriculum
from degrees.degree import StudyPlan, units_with_degrees
from degrees.degree_controller import degree_tab
from degrees.plan_course import units_with_courses
from units.academic_unit import (MAX_LEVELS, AcademicUnit, branch, log_staff, prefix_units,
    unit_choices, unit_tree, unit_trees, update_staff)
from units.calendar_form import CalendarForm
from units.institution_calendar import MAX_BREAKS, InstitutionCalendar
from units.professor_controller import professor_tab
from units.unit_access import UnitAccess
from units.unit_form import UnitForm
from units.unit_logo import LOGO_SIDE, delete_logo, delete_unit_folders, store_logo
from units.unit_professor import units_with_professors
from users import User

class UnitController:
    """ Lets administrators, and the heads of the units, see the institutions and their units, and
    add, change, and delete the ones that they manage """

    @staticmethod
    def get_institutions():
        """ Show the list of institutions, with their heads and how many units and sections they
        have. Heads see only the ones of their units """
        access = UnitAccess()
        sections = unit_section_counts()
        return flask.render_template('institutions.html', it={
            'title': gettext('Institutions'),
            'user': flask.session.get('user'),
            'access': access,
            'institutions': [{ 'unit': rows[0].unit, 'units': len(rows) - 1,
                'sections': sections.get(rows[0].unit.id, 0) }
                for rows in unit_trees() if access.sees(rows)],
        })

    @staticmethod
    def get_institution(unit_id: int):
        """ Show the institution of the given id """
        access = UnitAccess()
        institution = UnitController.find_institution(unit_id)
        return UnitController.show_institution(institution,
            CalendarForm.of_calendar(InstitutionCalendar.of_unit(institution)), access)

    @staticmethod
    def show_institution(institution: AcademicUnit, calendar_form: CalendarForm,
            access: UnitAccess):
        """ Show the page of the institution, with the tree of its units, their heads, and how many
        sections each one offers, and the given form of its calendar. Heads see it with the actions
        of the units that they manage, without the calendar """
        rows, sections = unit_tree(institution), unit_section_counts()
        access.require(access.sees(rows))
        return flask.render_template('institution.html', it={
            'title': institution.full_name(),
            'user': flask.session.get('user'),
            'access': access,
            'institution': institution,
            'rows': rows,
            # The units that the user heads here, for the note about what they manage
            'headed': [row.unit for row in rows if access.heads(row.unit)],
            'sections': sections,
            # How many units each one has inside it, which are deleted with it, and why some units
            # are not deleted
            'inside': collections.Counter(unit.id for row in rows for unit in row.unit.path()[:-1]),
            'obstacles': UnitController.delete_obstacles(rows, sections),
            # The last level takes no units inside it
            'max_level': MAX_LEVELS - 1,
            'calendar_form': calendar_form,
            'max_breaks': MAX_BREAKS,
            # The next Holy Week, in the language of the page
            'holy_week': [format_date(day, 'medium') for day in next_holy_week()],
            'breadcrumbs': [UnitController.institutions_link()],
        })

    @staticmethod
    def delete_obstacles(rows: list, sections: dict) -> dict:
        """ Return why the units of the rows (unit_tree()) that cannot be deleted are not, by their
        ids: they offer sections, counted by unit id in the given dictionary, or degrees, teach
        courses of study plans, or have professors, or they contain a unit that does """
        reasons = {}
        for offering, own, inside in (
                (sections, gettext('It offers sections'),
                    gettext('A unit inside it offers sections')),
                (units_with_degrees(), gettext('It offers degrees'),
                    gettext('A unit inside it offers degrees')),
                (units_with_courses(), gettext('It teaches courses of study plans'),
                    gettext('A unit inside it teaches courses of study plans')),
                (units_with_professors(), gettext('It has professors'),
                    gettext('A unit inside it has professors'))):
            for unit in [row.unit for row in rows if row.unit.id in offering]:
                reasons.setdefault(unit.id, own)
                for container in unit.path()[:-1]:
                    reasons.setdefault(container.id, inside)
        return reasons

    @staticmethod
    def add_unit(parent_id: int = None):
        """ Show the form of a new unit inside the one of the given id, or of a new institution
        without it, which only administrators add, and store it """
        access = UnitController.find_access()
        parent = None if parent_id is None else UnitController.find_unit(parent_id)
        access.require(access.may_add(parent) if parent else access.is_admin)
        form = UnitForm()
        # The parent of a new unit is the one of the URL
        del form.parent_id
        unit = AcademicUnit(parent_id=parent and parent.id)
        if form.validate_on_submit() and form.check_room(parent):
            head, logo = UnitController.check_form(form, unit, access)
            if not form.errors:
                db.session.add(unit)
                if UnitController.store(form, unit, head, logo):
                    log_event('academic_unit', { 'action': 'add', 'unit_id': unit.id,
                        **unit.values() })
                    return UnitController.saved(unit)
        title = (gettext('New institution') if parent is None
            else gettext('New unit of %(unit)s', unit=parent.full_name()))
        return UnitController.render(form, title, parent, unit, access)

    @staticmethod
    def edit_unit(unit_id: int):
        """ Show the page of the unit of the given id, with its form, and store its changes. Who
        heads the unit does not change it, so they only see its degrees and professors """
        access = UnitController.find_access()
        unit = UnitController.find_unit(unit_id)
        if flask.request.method == 'GET' and not access.manages(unit):
            access.require(access.may_add(unit))
            return UnitController.render(None, unit.full_name(), unit.parent or unit, unit, access)
        access.require(access.manages(unit))
        # Not from the unit itself, whose head is a user and not their username
        form = UnitForm(data=unit.values())
        if unit.parent_id is None:
            del form.parent_id
        else:
            form.parent_id.choices = choices(unit_choices(
                UnitController.possible_parents(unit, access)))
        if form.validate_on_submit():
            head, logo = UnitController.check_form(form, unit, access)
            if not form.errors:
                old_values = unit.values()
                if UnitController.store(form, unit, head, logo):
                    changes = { name: [old, unit.values()[name]]
                        for name, old in old_values.items() if unit.values()[name] != old }
                    if changes:
                        log_event('academic_unit', { 'action': 'update', 'unit_id': unit.id,
                            'changes': changes })
                    return UnitController.saved(unit)
        return UnitController.render(form, unit.full_name(), unit.parent or unit, unit, access)

    @staticmethod
    def delete_unit(unit_id: int):
        """ Delete the unit of the given id with the ones inside it, unless one of them offers
        sections or degrees, teaches courses of study plans, or has professors, and go back to its
        institution, or to the list of institutions if it was one """
        access = UnitAccess.for_change()
        unit = UnitController.find_unit(unit_id)
        access.require(access.manages(unit))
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
            # The foreign keys of its sections, degrees, courses, and professors, also of one added
            # meanwhile
            db.session.rollback()
            flask.flash(gettext('%(unit)s, or a unit inside it, offers sections or degrees,'
                ' teaches courses of study plans, or has professors, so it was not deleted.',
                unit=name), 'error')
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
    def find_access() -> UnitAccess:
        """ Return the access of the user to the form of a unit, with the units locked if the
        request sends it """
        return UnitAccess.for_change() if flask.request.method == 'POST' else UnitAccess()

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
    def possible_parents(unit: AcademicUnit, access: UnitAccess) -> list:
        """ Return the rows of the units of the institution of the given one where the user may put
        it: not itself nor the ones inside it, nor where its tree would go beyond MAX_LEVELS """
        rows = unit_tree(unit.institution())
        moved = branch(rows, unit)
        inside = { row.unit.id for row in moved }
        height = max(row.level for row in moved) - moved[0].level
        return [row for row in rows if row.unit.id not in inside
            and row.level + 1 + height < MAX_LEVELS and access.may_add(row.unit)]

    @staticmethod
    def check_form(form: UnitForm, unit: AcademicUnit, access: UnitAccess) -> tuple:
        """ Check the rules of the fields that need the database, the settings, or the picture of
        the logo, adding their errors to the form. Return the head and the new logo (make_logo()),
        None without them """
        form.check_name(unit)
        form.check_prefixes(unit)
        return form.read_head(unit, access), form.read_logo(unit)

    @staticmethod
    def store(form: UnitForm, unit: AcademicUnit, head: User | None, logo: bytes | None) -> bool:
        """ Store the unit with the data of the valid form, and give or take the staff role to its
        heads before and after the change. Return False, with an error in the form, if the head
        was deleted meanwhile, or if the logo cannot be written """
        heads = sorted({ user for user in (unit.head, head) if user is not None },
            key=lambda user: user.id)
        unit.name, unit.acronym = form.name.data, form.acronym.data
        unit.course_prefixes = form.course_prefixes.data or []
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
            form.head.errors.append(gettext('No registered user has this username nor email. A'
                ' person without an account must log in to VygOJ first.'))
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
    def render(form: UnitForm | None, title: str, place: AcademicUnit | None, unit: AcademicUnit,
            access: UnitAccess):
        """ Show the page of the unit with the given title: its form, or None for who may not
        change it, and its degrees and professors, unless it is new. place is a unit of its
        institution, or None for a new institution """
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
            # The user of the head field, whose name the page shows
            'head': form and form.chosen_head(unit, access),
            'degrees': degree_tab(unit) if unit.id else None,
            'professors': professor_tab(unit) if unit.id else None,
            'curriculum': UnitController.chosen_curriculum(unit),
            'access': access,
            'breadcrumbs': breadcrumbs,
            'back_url': breadcrumbs[-1]['href'],
        })

    @staticmethod
    def chosen_curriculum(unit: AcademicUnit) -> dict | None:
        """ Return the curriculum of the study plan of the unit that the URL chooses (?plan=<id>),
        in one of its emphases or in the common courses (Curriculum.chosen()), with the units that
        teach the courses with each prefix, or None without one. Stop the request with 404 if the
        unit has no such plan """
        if not unit.id or 'plan' not in flask.request.args:
            return None
        plan = StudyPlan.find(flask.request.args.get('plan', type=int))
        if plan is None or plan.degree.unit_id != unit.id:
            flask.abort(404)
        units = prefix_units(unit.institution())
        return { **Curriculum.chosen(plan).view(), 'prefixes': { prefix: { 'id': teaching_unit.id,
            'name': teaching_unit.full_name() } for prefix, teaching_unit in units.items() } }

    @staticmethod
    def institutions_link() -> dict:
        """ Return the breadcrumb of the list of institutions """
        return { 'href': flask.url_for('get_institutions'), 'text': gettext('Institutions') }

    @staticmethod
    def institution_link(institution: AcademicUnit) -> dict:
        """ Return the breadcrumb of the page of the institution """
        return { 'href': flask.url_for('get_institution', unit_id=institution.id),
            'text': institution.short_name() }
