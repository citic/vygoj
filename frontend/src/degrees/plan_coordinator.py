""" The requests that name who coordinates an emphasis of a study plan, or the courses that its
emphases share (degrees/coordinated.py), for who manages the degrees of its unit. They answer its
curriculum, as the ones of its courses (degrees/curriculum_controller.py) """
import flask

from activity_log import log_event
from db import db
from degrees.curriculum import Curriculum
from degrees.degree import StudyPlan
from degrees.plan_coordinator_form import PlanCoordinatorForm
from degrees.plan_emphasis import PlanEmphasis
from units.unit_change import changed_values, find_for_change, refuse_form

class PlanCoordinatorController:
    """ Names the coordinators of a study plan """

    @staticmethod
    def name_of_plan(plan_id: int):
        """ Name who coordinates the common courses of the plan of the given id, or nobody
        (remove_coordinator). All the courses of a plan without emphases are common, so nobody
        coordinates only them """
        plan, _ = find_for_change(StudyPlan, plan_id)
        if not plan.emphases:
            flask.abort(404)
        return PlanCoordinatorController.save(plan, plan, 'study_plan', 'plan_id')

    @staticmethod
    def name_of_emphasis(emphasis_id: int):
        """ Name who coordinates the emphasis of the given id, or nobody """
        emphasis, _ = find_for_change(PlanEmphasis, emphasis_id)
        return PlanCoordinatorController.save(emphasis, emphasis.plan, 'plan_emphasis',
            'emphasis_id')

    @staticmethod
    def save(item: StudyPlan | PlanEmphasis, plan: StudyPlan, event: str, id_name: str):
        """ Store who the form chooses in the plan or emphasis, log the event, and answer the
        curriculum of the plan in the emphasis of the URL, which the page shows """
        # A wrong one stops the request before the change
        curriculum = Curriculum.chosen(plan)
        form = PlanCoordinatorForm()
        if form.validate_on_submit():
            form.check(item.coordinator_id)
        if form.errors:
            return refuse_form(form)
        old_values = { 'coordinator_user_id': item.coordinator_id }
        item.coordinator_id = form.chosen_id()
        changes = changed_values(old_values, { 'coordinator_user_id': item.coordinator_id })
        db.session.commit()
        if changes:
            log_event(event, { 'action': 'update', id_name: item.id, 'changes': changes })
        return Curriculum(plan, curriculum.emphasis).answer()
