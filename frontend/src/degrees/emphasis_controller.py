""" The requests that add, change, and delete the emphases of a study plan
(degrees/plan_emphasis.py), for who manages the degrees of its unit. They answer its curriculum, as
the ones of its courses (degrees/curriculum_controller.py) """
import flask
from flask_babel import gettext

from activity_log import log_event
from db import db
from degrees.curriculum import Curriculum
from degrees.degree import StudyPlan
from degrees.plan_course import delete_unused_courses
from degrees.plan_emphasis import MAX_EMPHASES, EmphasisForm, PlanEmphasis
from units.unit_change import changed_values, find_for_change, refuse, refuse_form

class EmphasisController:
    """ Changes the emphases of a study plan """

    @staticmethod
    def add_emphasis(plan_id: int):
        """ Add an emphasis to the plan of the given id, whose courses are common to all of them
        until the user chooses their emphases. The plans that are of no career have none,
        nor the button that adds them """
        plan, _ = find_for_change(StudyPlan, plan_id)
        if not plan.is_career:
            flask.abort(404)
        if len(plan.emphases) >= MAX_EMPHASES:
            return refuse({ 'name': gettext('A study plan has at most %(count)d emphases.',
                count=MAX_EMPHASES) })
        return EmphasisController.save(plan, PlanEmphasis())

    @staticmethod
    def edit_emphasis(emphasis_id: int):
        """ Change the name of the emphasis of the given id """
        emphasis, _ = find_for_change(PlanEmphasis, emphasis_id)
        return EmphasisController.save(emphasis.plan, emphasis)

    @staticmethod
    def delete_emphasis(emphasis_id: int):
        """ Delete the emphasis of the given id, with the courses that are only in it """
        emphasis, _ = find_for_change(PlanEmphasis, emphasis_id)
        plan, name, own_courses = emphasis.plan, emphasis.name, emphasis.own_courses()
        for item in plan.courses:
            if item in own_courses:
                db.session.delete(item)
            elif emphasis in item.emphases:
                item.emphases.remove(emphasis)
        db.session.delete(emphasis)
        delete_unused_courses(plan.degree.institution_id)
        db.session.commit()
        log_event('plan_emphasis', { 'action': 'delete', 'emphasis_id': emphasis_id,
            'plan_id': plan.id, 'name': name, 'courses': len(own_courses) })
        return Curriculum(plan).answer()

    @staticmethod
    def save(plan: StudyPlan, emphasis: PlanEmphasis):
        """ Store the name of the form in the emphasis of the plan, new or not, and answer the
        curriculum in it, or the errors of the form """
        form = EmphasisForm()
        if form.validate_on_submit():
            form.check(plan, emphasis)
        if form.errors:
            return refuse_form(form)
        is_new, old_name = emphasis.id is None, emphasis.name
        emphasis.name = form.name.data
        if is_new:
            plan.emphases.append(emphasis)
        db.session.commit()
        if is_new:
            log_event('plan_emphasis', { 'action': 'add', 'emphasis_id': emphasis.id,
                'plan_id': plan.id, 'name': emphasis.name })
        elif changes := changed_values({ 'name': old_name }, { 'name': emphasis.name }):
            log_event('plan_emphasis', { 'action': 'update', 'emphasis_id': emphasis.id,
                'changes': changes })
        return Curriculum(plan, emphasis).answer()
