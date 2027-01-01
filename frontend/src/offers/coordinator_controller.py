""" The request that names who coordinates a course of an offer in its term
(offers/teaching_team.py), for administrators and who heads the unit that teaches the course, or a
unit that contains it. It comes from the courses of the offer, and answers them again, as the ones
that change its sections (offers/offered_section_controller.py). See "Teaching teams" in
design/readme.adoc """
import flask
from flask_babel import gettext

from activity_log import log_event
from db import commit_unique, db
from degrees.curriculum import chosen_emphasis
from offers.coordinator_form import CoordinatorForm
from offers.offered_course import offered_courses
from offers.offered_section_controller import OfferedSectionController
from offers.plan_offer import PlanOffer
from offers.teaching_team import TeachingTeam
from units.unit_change import changed_values, find_for_change, refuse, refuse_form

class CoordinatorController:
    """ Changes the coordinators of the courses of an offer """

    @staticmethod
    def name_coordinator(offer_id: int, course_id: int):
        """ Name who coordinates the course of the given id, which the offer of the given id shows,
        in the term of the offer, or nobody (remove_coordinator), and whether they see the grades of
        its sections, if the institution lets its units decide it """
        offer, access = find_for_change(PlanOffer, offer_id)
        offered = next((offered for offered in offered_courses(offer)
            if offered.course.id == course_id), None)
        if offered is None:
            flask.abort(404)
        access.require(access.may_add(offered.course.unit))
        # A wrong one stops the request before the change
        chosen_emphasis(offer.plan)
        team = offered.team or TeachingTeam(course=offered.course, year=offer.year,
            term=offer.term, kind=offer.kind)
        old_values, form = coordinator_fields(team), CoordinatorForm()
        if not offered.course.unit.institution().coordinators_see_grades:
            del form.sees_grades
        if form.validate_on_submit():
            form.check(team.coordinator_id)
        if form.errors:
            return refuse_form(form)
        chosen_id = form.chosen_id()
        # The permission is of a person, so another coordinator does not take the one that the
        # institution no longer lets the unit decide
        sees_grades = (form.sees_grades.data if 'sees_grades' in form
            else team.sees_grades and chosen_id == team.coordinator_id)
        team.coordinator_id = chosen_id
        team.sees_grades = chosen_id is not None and bool(sees_grades)
        changes = changed_values(old_values, coordinator_fields(team))
        if changes:
            db.session.add(team)
            if not commit_unique():
                # The units are locked, but not the users
                return refuse({ 'coordinator': gettext('The coordinator could not be saved, because'
                    ' something changed meanwhile. Reload the page and try again.') })
            log_event('teaching_team', { 'action': 'update', 'team_id': team.id,
                'team_code': team.code(), 'changes': changes })
        return OfferedSectionController.answer(offer)

def coordinator_fields(team: TeachingTeam) -> dict:
    """ Return what the form changes of the team, for the activity log """
    return { 'coordinator_user_id': team.coordinator_id, 'sees_grades': bool(team.sees_grades) }
