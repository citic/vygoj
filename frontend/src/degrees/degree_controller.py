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
from degrees.plan_course import copy_courses, course_counts, delete_unused_courses
from offers.plan_offer import offers_of
from units.academic_unit import AcademicUnit
from units.unit_change import changed_values, find_for_change, refuse, refuse_form
from units.unit_viewer import UnitViewer

# The event of the activity log of each kind of row, and the name of its id
EVENTS = { Degree: ('degree', 'degree_id'), StudyPlan: ('study_plan', 'plan_id') }

def degree_tab(viewer: UnitViewer) -> dict:
    """ Return what the tab of the degrees of a unit shows (degree_macros.html) to the user or
    visitor: each degree with the plans that they see, as [(degree, [(plan, state)])], and the forms
    only for who changes them. The forms are empty: the script fills them with the values of the row
    that the user edits """
    unit = viewer.unit
    tab = { 'unit': unit, 'can_edit': viewer.can_edit, 'levels': DEGREE_LEVELS,
        'plan_states': PLAN_STATES, 'degrees': [(degree, [(plan, state)
            for plan, state in degree.plan_rows() if viewer.sees_plan(plan)])
            for degree in degrees_of(unit)] }
    if viewer.can_edit:
        tab.update(course_counts=course_counts(unit), offered_plans=set(offers_of(unit)),
            degree_form=DegreeForm(formdata=None), plan_form=PlanForm(formdata=None))
    return tab

class DegreeController:
    """ Changes the degrees of a unit and their plans """

    @staticmethod
    def add_degree(unit_id: int):
        """ Add a degree to the unit of the given id """
        unit, _ = find_for_change(AcademicUnit, unit_id)
        if len(degrees_of(unit)) >= MAX_DEGREES:
            return refuse({ 'code': gettext('A unit offers at most %(count)d degrees.',
                count=MAX_DEGREES) })
        return DegreeController.save(DegreeForm(), Degree(unit_id=unit.id,
            institution_id=unit.institution().id))

    @staticmethod
    def edit_degree(degree_id: int):
        """ Change the degree of the given id """
        return DegreeController.save(DegreeForm(), find_for_change(Degree, degree_id)[0])

    @staticmethod
    def delete_degree(degree_id: int):
        """ Delete the degree of the given id with its plans """
        degree, _ = find_for_change(Degree, degree_id)
        return DegreeController.delete([*degree.plans, degree], degree.unit,
            gettext('%(degree)s deleted.', degree=degree.full_name()))

    @staticmethod
    def add_plan(degree_id: int):
        """ Add a study plan to the degree of the given id """
        return DegreeController.save_new_plan(find_for_change(Degree, degree_id)[0])

    @staticmethod
    def copy_plan(plan_id: int):
        """ Add to the degree of the study plan of the given id another one with its courses and
        emphases, as the next plan of a degree usually starts """
        source, _ = find_for_change(StudyPlan, plan_id)
        return DegreeController.save_new_plan(source.degree, source)

    @staticmethod
    def save_new_plan(degree: Degree, source: StudyPlan | None = None):
        """ Store a new study plan of the degree, with the data of the form, and with the courses of
        the source plan, if any """
        if len(degree.plans) >= MAX_PLANS:
            return refuse({ 'code': gettext('A degree has at most %(count)d study plans.',
                count=MAX_PLANS) })
        return DegreeController.save(PlanForm(), StudyPlan(degree_id=degree.id), source)

    @staticmethod
    def edit_plan(plan_id: int):
        """ Change the study plan of the given id """
        return DegreeController.save(PlanForm(), find_for_change(StudyPlan, plan_id)[0])

    @staticmethod
    def delete_plan(plan_id: int):
        """ Delete the study plan of the given id """
        plan, _ = find_for_change(StudyPlan, plan_id)
        return DegreeController.delete([plan], plan.unit,
            gettext('Plan %(plan)s of %(degree)s deleted.', plan=plan.code,
                degree=plan.degree.full_name()))

    @staticmethod
    def save(form: DegreeForm | PlanForm, item: Degree | StudyPlan,
            source: StudyPlan | None = None):
        """ Store the data of the form in the degree or plan, new or not, and answer the table of
        the degrees of the unit, or the errors of the form. A new plan takes the courses of the
        source, if any """
        if form.validate_on_submit():
            form.check(item)
        if form.errors:
            return refuse_form(form)
        event, id_name = EVENTS[type(item)]
        is_new, old_values = item.id is None, item.values()
        form.populate_obj(item)
        if is_new:
            db.session.add(item)
        if source:
            copy_courses(source, item)
        db.session.commit()
        values = item.values()
        if is_new:
            origin = { 'source_plan_id': source.id, 'courses': len(item.courses) } if source else {}
            log_event(event, { 'action': 'add', id_name: item.id,
                **DegreeController.place(item), **values, **origin })
        else:
            changes = changed_values(old_values, values)
            if changes:
                log_event(event, { 'action': 'update', id_name: item.id, 'changes': changes })
        return flask.render_template('degrees.html', it=degree_tab(UnitViewer(item.unit)))

    @staticmethod
    def delete(items: list, unit: AcademicUnit, message: str):
        """ Delete the given degree or plans, and go back to the degrees of the unit. A plan with
        offers of courses stays, and so does its degree """
        page = flask.url_for('get_unit', unit_id=unit.id, _anchor='degrees')
        offers = offers_of(unit)
        if any(isinstance(item, StudyPlan) and item.id in offers for item in items):
            flask.flash(gettext('A study plan with offers of courses is not deleted. Delete its'
                ' offers first.'), 'error')
            return flask.redirect(page)
        events = [(EVENTS[type(item)], item.id, { **DegreeController.place(item),
            **item.values(), **DegreeController.lost_courses(item) }) for item in items]
        for item in items:
            db.session.delete(item)
        delete_unused_courses(unit.institution().id)
        db.session.commit()
        for (event, id_name), item_id, values in events:
            log_event(event, { 'action': 'delete', id_name: item_id, **values })
        flask.flash(message, 'warning')
        return flask.redirect(page)

    @staticmethod
    def place(item: Degree | StudyPlan) -> dict:
        """ Return the id of what contains the degree or plan, for the activity log """
        return ({ 'unit_id': item.unit_id } if isinstance(item, Degree)
            else { 'degree_id': item.degree_id })

    @staticmethod
    def lost_courses(item: Degree | StudyPlan) -> dict:
        """ Return how many courses are deleted with the plan, for the activity log """
        return { 'courses': len(item.courses) } if isinstance(item, StudyPlan) else {}
