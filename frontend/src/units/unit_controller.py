""" The public directory of the academic units (units/academic_unit.py): the list of the
institutions, with the requests of new ones (units/request_controller.py), and the page of each one,
with the tree of its units. There administrators manage them, and the heads of the units the ones
inside theirs (units/unit_access.py), with the form of the calendar of the institution, only for
administrators and its head (units/calendar_controller.py stores it), and the form of a unit, a new
one or the one of its page (units/unit_page.py), which has the user who heads it. A change of the
heads changes who has the staff role. A unit is deleted with the ones inside it, unless one of them
offers sections or degrees, or has professors, nor an institution with single sign-on providers. See
"Academic units" in design/readme.adoc """

import collections

import flask
from flask_babel import format_date, gettext, ngettext
from sqlalchemy.exc import IntegrityError

from activity_log import log_event
from courses.course_section import unit_section_counts
from courses.section_calendar import next_holy_week
from db import db
from forms import choices
from degrees.degree import units_with_degrees
from degrees.plan_course import units_with_courses
from sso_provider import institutions_with_providers
from units.academic_unit import (MAX_LEVELS, AcademicUnit, branch, institutions, log_staff,
    unit_choices, unit_tree, update_staff)
from units.calendar_form import CalendarForm
from units.institution_calendar import MAX_BREAKS, InstitutionCalendar
from units.institution_request import request_view
from units.institution_stats import STAT_NAMES, institution_stats
from units.unit_access import UnitAccess
from units.unit_form import UnitForm
from units.unit_logo import LOGO_SIDE, delete_logo, delete_unit_folders, store_logo
from units.unit_professor import units_with_professors
from users import User

class UnitController:
    """ Shows the institutions and their units to everybody, and lets administrators, and the heads
    of the units, add, change, and delete the ones that they manage """

    @staticmethod
    def get_institutions():
        """ Show the public list of institutions, with their types and statistics, and, for
        administrators, their heads and the pending requests of others. A professor also sees
        theirs """
        stats = institution_stats()
        return flask.render_template('institutions.html', it={
            'title': gettext('Institutions'),
            'user': flask.session.get('user'),
            'access': UnitAccess(is_public=True),
            'stat_names': STAT_NAMES,
            'institutions': [{ 'unit': institution, 'stats': stats[institution.id] }
                for institution in institutions()],
            **request_view(),
        })

    @staticmethod
    def get_institution(unit_id: int):
        """ Show the public page of the institution of the given id """
        access = UnitAccess(is_public=True)
        institution = UnitController.find_institution(unit_id)
        return UnitController.show_institution(institution,
            CalendarForm.of_calendar(InstitutionCalendar.of_unit(institution)), access)

    @staticmethod
    def show_institution(institution: AcademicUnit, calendar_form: CalendarForm,
            access: UnitAccess):
        """ Show the page of the institution, with its type and statistics, and the tree of its
        units, as links to their pages.
        Only who manages it or a unit of it sees also their heads, how many sections each one
        offers, and the actions of the units that they manage, and only administrators and its head
        the given form of its calendar """
        rows = unit_tree(institution)
        is_manager = access.sees(rows)
        sections = unit_section_counts() if is_manager else {}
        return flask.render_template('institution.html', it={
            'title': institution.full_name(),
            'user': flask.session.get('user'),
            'access': access,
            'is_manager': is_manager,
            'institution': institution,
            'stats': institution_stats(institution.id)[institution.id],
            'rows': rows,
            # The units that the user heads here, for the note about what they manage
            'headed': [row.unit for row in rows if access.heads(row.unit)],
            'sections': sections,
            # How many units each one has inside it, which are deleted with it, and why some units
            # are not deleted
            'inside': collections.Counter(unit.id for row in rows for unit in row.unit.path()[:-1]),
            'obstacles': UnitController.delete_obstacles(rows, sections) if is_manager else {},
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
        courses of study plans, or have professors, or they contain a unit that does, or users log
        in with a provider of the institution """
        reasons = {}
        for offering, own, inside in (
                (sections, gettext('It offers sections'),
                    gettext('A unit inside it offers sections')),
                (units_with_degrees(), gettext('It offers degrees'),
                    gettext('A unit inside it offers degrees')),
                (units_with_courses(), gettext('It teaches courses of study plans'),
                    gettext('A unit inside it teaches courses of study plans')),
                (units_with_professors(), gettext('It has professors'),
                    gettext('A unit inside it has professors')),
                # Only institutions have them, which are inside no other unit
                (institutions_with_providers(), gettext('It has single sign-on providers'), '')):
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
        if parent is not None:
            form.remove_institution_fields()
        unit = AcademicUnit(parent_id=parent and parent.id)
        if form.validate_on_submit() and form.check_room(parent):
            head, logo = UnitController.check_form(form, unit, access)
            if not form.errors:
                db.session.add(unit)
                if UnitController.store(form, unit, head, logo):
                    log_event('academic_unit', { 'action': 'add', 'unit_id': unit.id,
                        **unit.values() })
                    return UnitController.saved(unit)
        return UnitController.show_new_unit(form, parent, unit, access)

    @staticmethod
    def make_form(unit: AcademicUnit, access: UnitAccess) -> UnitForm:
        """ Return the form of the unit, which exists, with its data or the ones of the request.
        The head of an institution does not change what identifies it """
        # Not from the unit itself, whose head is a user and not their username. A unit without the
        # code of a campus has an empty field, not 00
        form = UnitForm(data={ **unit.values(), 'campus_code': unit.campus_code or None })
        if unit.parent_id is None:
            del form.parent_id
        else:
            form.remove_institution_fields()
            form.parent_id.choices = choices(unit_choices(
                UnitController.possible_parents(unit, access)))
        if not access.manages(unit):
            form.fix_identity()
        return form

    @staticmethod
    def delete_unit(unit_id: int):
        """ Delete the unit of the given id with the ones inside it, unless one of them offers
        sections or degrees, teaches courses of study plans, or has professors, or it is an
        institution with single sign-on providers, and go back to its institution, or to the list
        of institutions if it was one """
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
            # The foreign keys of its sections, degrees, courses, professors, and providers, also of
            # one added meanwhile
            db.session.rollback()
            flask.flash(gettext('%(unit)s, or a unit inside it, offers sections or degrees,'
                ' teaches courses of study plans, or has professors or single sign-on providers, so'
                ' it was not deleted.',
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
        form.check_code(unit)
        form.check_prefixes(unit)
        if 'email_domains' in form:
            form.email_domains.check_owner(unit)
        return form.read_head(unit, access), form.read_logo(unit)

    @staticmethod
    def store(form: UnitForm, unit: AcademicUnit, head: User | None, logo: bytes | None) -> bool:
        """ Store the unit with the data of the valid form, and give or take the staff role to its
        heads before and after the change. Return False, with an error in the form, if the head
        was deleted meanwhile, or if the logo cannot be written """
        heads = sorted({ user for user in (unit.head, head) if user is not None },
            key=lambda user: user.id)
        unit.name, unit.acronym, unit.code = form.name.data, form.acronym.data, form.code.data
        unit.course_prefixes = form.course_prefixes.data or []
        unit.campus, unit.campus_code = form.campus.data, form.campus_code.code()
        if 'parent_id' in form:
            unit.parent_id = form.parent_id.data
        if 'institution_type' in form:
            unit.institution_type = form.institution_type.data
            unit.coordinators_see_grades = form.coordinators_see_grades.data
            unit.set_email_domains(form.email_domains.data or [])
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
    def show_new_unit(form: UnitForm, parent: AcademicUnit | None, unit: AcademicUnit,
            access: UnitAccess):
        """ Show the form of a new unit inside the given one, or of a new institution """
        breadcrumbs = [UnitController.institutions_link()]
        if parent is not None:
            breadcrumbs.append(UnitController.institution_link(parent.institution()))
        title = (gettext('New institution') if parent is None
            else gettext('New unit of %(unit)s', unit=parent.full_name()))
        return UnitController.render(title, unit, breadcrumbs,
            **UnitController.form_view(form, unit, access, breadcrumbs[-1]['href']))

    @staticmethod
    def form_view(form: UnitForm, unit: AcademicUnit, access: UnitAccess, back_url: str) -> dict:
        """ Return what the page needs to show the form of the unit """
        return { 'form': form, 'access': access, 'back_url': back_url,
            'media_hosts': flask.current_app.config['MEDIA_HOSTS'], 'logo_side': LOGO_SIDE,
            # The user of the head field, whose name the page shows
            'head': form.chosen_head(unit, access) }

    @staticmethod
    def render(title: str, unit: AcademicUnit, breadcrumbs: list, **view):
        """ Show the page of the unit, maybe a new one, with the given parts (academic_unit.html)
        """
        return flask.render_template('academic_unit.html', it={ 'title': title, 'unit': unit,
            'user': flask.session.get('user'), 'breadcrumbs': breadcrumbs, **view })

    @staticmethod
    def institutions_link() -> dict:
        """ Return the breadcrumb of the list of institutions """
        return { 'href': flask.url_for('get_institutions'), 'text': gettext('Institutions') }

    @staticmethod
    def institution_link(institution: AcademicUnit) -> dict:
        """ Return the breadcrumb of the page of the institution """
        return { 'href': flask.url_for('get_institution', unit_id=institution.id),
            'text': institution.short_name() }

    @staticmethod
    def unit_links(unit: AcademicUnit, page_url: str) -> list:
        """ Return the breadcrumbs of a page inside the one of the unit, whose address, with its
        tab, is the given one """
        return [UnitController.institutions_link(),
            UnitController.institution_link(unit.institution()),
            { 'href': page_url, 'text': unit.short_name() }]
