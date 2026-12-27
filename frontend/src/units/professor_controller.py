""" The requests that add, change, and remove the professors of an academic unit
(units/unit_professor.py), for administrators and who heads the unit, or a unit that contains it.
They come from the Professors tab of the page of the unit (units/unit_controller.py). See
"Professors of the units" in design/readme.adoc """
import flask
from flask_babel import gettext

from activity_log import log_event
from db import commit_unique, db
from units.academic_unit import AcademicUnit
from units.head_search import answer_users, found_users, user_view
from units.professor_form import ProfessorForm
from units.unit_access import UnitAccess
from units.unit_change import ask, changed_values, find_for_change, refuse, refuse_form
from units.unit_professor import (APPOINTMENTS, MAX_PROFESSORS, MAX_WEEKLY_HOURS,
    PROFESSOR_STATUSES, UnitProfessor, base_of, base_view, choose_base, professor_rows, units_of)
from units.unit_viewer import UnitViewer
from users import User, sorted_roles

def professor_tab(viewer: UnitViewer) -> dict:
    """ Return what the tab of the professors of a unit shows (professor_macros.html) to the user or
    visitor. Who does not change them sees only their names, base units, and appointments, and, if
    they are one of them, their own row, with their hours and status. The form is empty: the script
    fills it with the values of the row that the user edits """
    unit, rows = viewer.unit, professor_rows(viewer.unit)
    tab = { 'unit': unit, 'can_edit': viewer.can_edit, 'appointments': APPOINTMENTS,
        'statuses': PROFESSOR_STATUSES }
    if viewer.can_edit:
        tab.update(form=ProfessorForm(formdata=None), max_hours=MAX_WEEKLY_HOURS)
    else:
        user_id = User.logged_id()
        tab['own'] = next((row for row in rows if row.professor.user_id == user_id), None)
        rows = [row for row in rows if row.is_public()]
    return { **tab, 'current': [row for row in rows if not row.is_former()],
        'former': [row for row in rows if row.is_former()] }

class ProfessorController:
    """ Changes the professors of a unit. Each change answers their tables again """

    @staticmethod
    def add_professor(unit_id: int):
        """ Add a registered user to the professors of the unit of the given id, which gives them
        the role of professor """
        unit, access = find_for_change(AcademicUnit, unit_id)
        count = db.session.scalar(db.select(db.func.count()).select_from(UnitProfessor)
            .where(UnitProfessor.unit_id == unit.id))
        if count >= MAX_PROFESSORS:
            return refuse({ 'user': gettext('A unit has at most %(count)d professors.',
                count=MAX_PROFESSORS) })
        form = ProfessorForm()
        user = form.read_user(unit, access) if form.validate_on_submit() else None
        if user is None:
            return refuse_form(form)
        return ProfessorController.save(form, UnitProfessor(unit=unit, user=user, is_base=False,
            institution_id=unit.institution().id))

    @staticmethod
    def edit_professor(professor_id: int):
        """ Change the data of the professor of a unit of the given id """
        professor, _ = find_for_change(UnitProfessor, professor_id)
        form = ProfessorForm()
        if not form.validate_on_submit():
            return refuse_form(form)
        return ProfessorController.save(form, professor)

    @staticmethod
    def save(form: ProfessorForm, professor: UnitProfessor):
        """ Store the data of the valid form in the professor, a new one or not, and answer the
        tables of the unit, or ask first if it takes the place of the base unit where they work """
        unit, user, is_new = professor.unit, professor.user, professor.id is None
        old_base = base_of([place for place in units_of([user.id], unit.institution())[user.id]
            if place is not professor])
        takes_base = form.is_base.data and old_base is not None
        if (takes_base and not old_base.is_former()
                and form.replaced_base_id.data != old_base.unit_id):
            return ask(gettext('The base unit of %(name)s is %(base)s. Change it to %(unit)s?',
                name=user.fullname or user.username, base=old_base.unit.short_name(),
                unit=unit.short_name()), { 'replaced_base_id': old_base.unit_id })
        old_values, old_status = professor.logged_values(), professor.status
        replaced = {}
        if takes_base:
            # Before the other one, since a professor never has two
            replaced = { 'old_base_unit_id': old_base.unit_id }
            old_base.is_base = False
            db.session.flush()
        # Who has no other base unit has this one, whatever the form sends
        professor.is_base = takes_base or old_base is None
        professor.appointment = form.appointment.data
        professor.weekly_hours, professor.status = form.weekly_hours.data, form.status.data
        old_roles = ProfessorController.give_role(user) if is_new else user.roles
        db.session.add(professor)
        new_roles, username = user.roles, user.username
        if not commit_unique():
            return refuse({ 'user': gettext('The user was deleted meanwhile.') })
        if is_new:
            log_event('unit_professor', { 'action': 'add', **professor_ids(professor),
                **professor.logged_values(), **replaced })
        else:
            changes = changed_values(old_values, professor.logged_values())
            # That it changed, but not its values, which may tell the health of the professor
            status = { 'status_changed': True } if professor.status != old_status else {}
            if changes or status:
                log_event('unit_professor', { 'action': 'update', **professor_ids(professor),
                    'changes': changes, **status, **replaced })
        if new_roles != old_roles:
            log_event('user_update', { 'username': username,
                'changes': { 'roles': [old_roles, new_roles] } })
        return flask.render_template('unit_professors.html', it=professor_tab(UnitViewer(unit)))

    @staticmethod
    def give_role(user: User) -> list:
        """ Give the role of professor to the user, in the transaction of the request, and return
        the roles that they had """
        # The session may have read them before the lock of the units, e.g. the ones of the logged
        # user, and an administrator may have changed them meanwhile
        db.session.refresh(user, ['roles'])
        old_roles = user.roles
        user.roles = sorted_roles({ *old_roles, 'professor' })
        return old_roles

    @staticmethod
    def delete_professor(professor_id: int):
        """ Remove the professor of the given id from their unit, e.g. one added by mistake, and
        return to the page of the unit. They keep the role of professor, and another of their units
        takes the place of the base one """
        professor, _ = find_for_change(UnitProfessor, professor_id)
        unit_id, data = professor.unit_id, { **professor_ids(professor),
            **professor.logged_values() }
        others = [place for place in units_of([professor.user_id],
            professor.unit.institution())[professor.user_id] if place is not professor]
        db.session.delete(professor)
        if professor.is_base and others:
            db.session.flush()
            base = choose_base(others)
            base.is_base = True
            data['new_base_unit_id'] = base.unit_id
        db.session.commit()
        log_event('unit_professor', { 'action': 'delete', **data })
        return flask.redirect(flask.url_for('get_unit', unit_id=unit_id, _anchor='professors'))

    @staticmethod
    def find_users(unit_id: int):
        """ Answer the users that the text of the URL (?q=...) finds for the form of a new professor
        of the unit of the given id, the same ones as for its head (HeadController), as JSON, each
        one also with their base unit (base_view()) """
        access, unit = UnitAccess(), AcademicUnit.find(unit_id)
        if unit is None:
            flask.abort(404)
        access.require(access.may_add(unit))
        users, more = found_users(access)
        places = units_of([user.id for user in users], unit.institution())
        return answer_users([{ **user_view(user, access),
            'base': base_view(places[user.id], unit) } for user in users], more)

def professor_ids(professor: UnitProfessor) -> dict:
    """ Return the ids of a professor of a unit for the activity log """
    return { 'unit_professor_id': professor.id, 'unit_id': professor.unit_id,
        'professor_user_id': professor.user_id }
