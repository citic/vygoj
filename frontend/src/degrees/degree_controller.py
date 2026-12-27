""" The requests that add, change, and delete the degrees of an academic unit and their study plans
(degrees/degree.py), for administrators and who heads the unit, or a unit that contains it. They
come from the Degrees tab of the page of the unit (units/unit_controller.py). See "Degrees" in
design/readme.adoc """
import flask
from flask_babel import gettext

from activity_log import log_event
from db import db
from degrees.degree import (DEGREE_LEVELS, MAX_DEGREES, MAX_PLANS, PLAN_STATES, Degree, StudyPlan,
    degrees_of)
from degrees.degree_form import DegreeForm, PlanForm
from units.academic_unit import AcademicUnit
from units.unit_access import UnitAccess

# The event of the activity log of each kind of row, and the name of its id
EVENTS = { Degree: ('degree', 'degree_id'), StudyPlan: ('study_plan', 'plan_id') }

def degree_tab(unit: AcademicUnit) -> dict:
    """ Return what the tab of the degrees of the unit shows (degree_macros.html). Its forms are
    empty: the script fills them with the values of the row that the user edits """
    return { 'unit': unit, 'degrees': degrees_of(unit), 'levels': DEGREE_LEVELS,
        'plan_states': PLAN_STATES, 'degree_form': DegreeForm(formdata=None),
        'plan_form': PlanForm(formdata=None) }

class DegreeController:
    """ Changes the degrees of a unit and their plans """

    @staticmethod
    def add_degree(unit_id: int):
        """ Add a degree to the unit of the given id """
        unit = DegreeController.find(AcademicUnit, unit_id)
        if len(degrees_of(unit)) >= MAX_DEGREES:
            return DegreeController.refuse({ 'code': gettext('A unit offers at most %(count)d'
                ' degrees.', count=MAX_DEGREES) })
        return DegreeController.save(DegreeForm(), Degree(unit_id=unit.id,
            institution_id=unit.institution().id))

    @staticmethod
    def edit_degree(degree_id: int):
        """ Change the degree of the given id """
        return DegreeController.save(DegreeForm(), DegreeController.find(Degree, degree_id))

    @staticmethod
    def delete_degree(degree_id: int):
        """ Delete the degree of the given id with its plans """
        degree = DegreeController.find(Degree, degree_id)
        return DegreeController.delete([*degree.plans, degree], degree.unit,
            gettext('%(degree)s deleted.', degree=degree.full_name()))

    @staticmethod
    def add_plan(degree_id: int):
        """ Add a study plan to the degree of the given id """
        degree = DegreeController.find(Degree, degree_id)
        if len(degree.plans) >= MAX_PLANS:
            return DegreeController.refuse({ 'code': gettext('A degree has at most %(count)d'
                ' study plans.', count=MAX_PLANS) })
        return DegreeController.save(PlanForm(), StudyPlan(degree_id=degree.id))

    @staticmethod
    def edit_plan(plan_id: int):
        """ Change the study plan of the given id """
        return DegreeController.save(PlanForm(), DegreeController.find(StudyPlan, plan_id))

    @staticmethod
    def delete_plan(plan_id: int):
        """ Delete the study plan of the given id """
        plan = DegreeController.find(StudyPlan, plan_id)
        return DegreeController.delete([plan], plan.degree.unit,
            gettext('Plan %(plan)s of %(degree)s deleted.', plan=plan.code,
                degree=plan.degree.full_name()))

    @staticmethod
    def find(model: type, item_id: int) -> AcademicUnit | Degree | StudyPlan:
        """ Return the unit, degree, or plan of the given id, whose degrees the user is about to
        change, or stop the request with 404 if it does not exist, or with 403 if the user may not
        change them. The units are locked before (UnitAccess.for_change()), so two changes at once
        never share a code nor exceed the limits """
        access = UnitAccess.for_change()
        item = model.find(item_id)
        if item is None:
            flask.abort(404)
        access.require(access.may_add(DegreeController.unit_of(item)))
        return item

    @staticmethod
    def unit_of(item: AcademicUnit | Degree | StudyPlan) -> AcademicUnit:
        """ Return the unit that offers the degree or the one of the plan, or the unit itself """
        if isinstance(item, StudyPlan):
            item = item.degree
        return item.unit if isinstance(item, Degree) else item

    @staticmethod
    def save(form: DegreeForm | PlanForm, item: Degree | StudyPlan):
        """ Store the data of the form in the degree or plan, new or not, and answer the table of
        the degrees of the unit, or the errors of the form """
        if form.validate_on_submit():
            form.check(item)
        if form.errors:
            return DegreeController.refuse({ name: errors[0]
                for name, errors in form.errors.items() })
        event, id_name = EVENTS[type(item)]
        is_new, old_values = item.id is None, item.values()
        form.populate_obj(item)
        if is_new:
            db.session.add(item)
        db.session.commit()
        values = item.values()
        if is_new:
            log_event(event, { 'action': 'add', id_name: item.id,
                **DegreeController.place(item), **values })
        else:
            changes = { name: [old, values[name]] for name, old in old_values.items()
                if values[name] != old }
            if changes:
                log_event(event, { 'action': 'update', id_name: item.id, 'changes': changes })
        return flask.render_template('degrees.html', it=degree_tab(
            DegreeController.unit_of(item)))

    @staticmethod
    def delete(items: list, unit: AcademicUnit, message: str):
        """ Delete the given degree or plans, and go back to the degrees of the unit """
        events = [(EVENTS[type(item)], item.id, { **DegreeController.place(item),
            **item.values() }) for item in items]
        for item in items:
            db.session.delete(item)
        db.session.commit()
        for (event, id_name), item_id, values in events:
            log_event(event, { 'action': 'delete', id_name: item_id, **values })
        flask.flash(message, 'warning')
        return flask.redirect(flask.url_for('edit_unit', unit_id=unit.id, _anchor='degrees'))

    @staticmethod
    def place(item: Degree | StudyPlan) -> dict:
        """ Return the id of what contains the degree or plan, for the activity log """
        return ({ 'unit_id': item.unit_id } if isinstance(item, Degree)
            else { 'degree_id': item.degree_id })

    @staticmethod
    def refuse(errors: dict):
        """ Answer the errors of a form, as {name of the field: error} """
        return flask.jsonify(errors=errors), 400
