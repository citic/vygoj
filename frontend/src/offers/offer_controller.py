""" The requests that add, change, publish, and delete the offers of the study plans of an academic
unit (offers/plan_offer.py), for administrators and who heads the unit, or a unit that contains it,
and what the Offer tab of the page of the unit shows (units/unit_page.py). See "Offers of courses"
in design/readme.adoc """
import dataclasses

import flask
from flask_babel import gettext

from activity_log import log_event
from db import db
from degrees.curriculum import Curriculum
from degrees.degree import PLAN_STATES, StudyPlan, degrees_of
from degrees.plan_course import ELECTIVES, InstitutionCourse, term_name
from offers.offer_form import OfferForm
from offers.plan_offer import (MAX_OFFERS, OFFER_DURATIONS, OFFER_STATES, PlanOffer, next_term,
    offers_of)
from units.unit_change import changed_values, find_for_change, refuse, refuse_form
from units.unit_viewer import UnitViewer

@dataclasses.dataclass
class OfferedCourse:
    """ A course that the unit teaches in a study plan """
    course: InstitutionCourse
    # The terms of the plan that have it, usually one, from 1, or ELECTIVES. The emphases of a plan
    # may have it in different terms
    terms: list

    def term_names(self) -> str:
        """ Return the names of its terms, e.g. Term IV """
        return ', '.join(map(term_name, self.terms))

def offered_courses(plan: StudyPlan) -> list:
    """ Return the courses of the plan, in every emphasis, that its unit, or one inside it, teaches,
    as OfferedCourse, in the order of the curriculum, with the electives at the end. The other
    units offer their own courses, and the slots (e.g. OPT-) are not courses """
    courses = {}
    for item in Curriculum(plan).plan_items:
        if item.course is None or plan.unit not in item.teaching_unit.path():
            continue
        offered = courses.setdefault(item.course_id, OfferedCourse(item.course, []))
        term = item.term or ELECTIVES
        if term not in offered.terms:
            offered.terms.append(term)
    return list(courses.values())

def offer_tab(viewer: UnitViewer) -> dict:
    """ Return what the Offer tab of the page of a unit shows (offer_macros.html) to the user or
    visitor: the study plans that started or will, with the offers that they see, as [(plan, state,
    [PlanOffer])], and the form only for who changes them. The others only get the plans that have
    offers. The form is empty: the script fills it with the values of the row """
    offers = offers_of(viewer.unit)
    plans = [(plan, state, list(filter(viewer.sees_offer, offers.get(plan.id, ()))))
        for degree in degrees_of(viewer.unit) for plan, state in degree.plan_rows()]
    tab = { 'unit': viewer.unit, 'can_edit': viewer.can_edit, 'plan_states': PLAN_STATES,
        'states': OFFER_STATES, 'durations': OFFER_DURATIONS,
        'plans': [(plan, state, seen) for plan, state, seen in plans
            if seen or viewer.can_edit and state != 'preparation'] }
    if viewer.can_edit:
        tab.update(form=OfferForm(formdata=None), next_term=next_term())
    return tab

def chosen_offer(viewer: UnitViewer) -> dict | None:
    """ Return what the page of the unit shows of the offer that its URL chooses (?offer=<id>), or
    None without one. Stop the request with 404 if the unit has no such offer, or if the viewer does
    not see it """
    if 'offer' not in flask.request.args:
        return None
    offer = PlanOffer.find(flask.request.args.get('offer', type=int))
    if offer is None or offer.unit.id != viewer.unit.id or not viewer.sees_offer(offer):
        flask.abort(404)
    return { 'offer': offer, 'courses': offered_courses(offer.plan) }

class OfferController:
    """ Changes the offers of the study plans of a unit """

    @staticmethod
    def add_offer(plan_id: int):
        """ Add an offer to the study plan of the given id, in preparation """
        plan, _ = find_for_change(StudyPlan, plan_id)
        count = db.session.scalar(db.select(db.func.count()).select_from(PlanOffer)
            .where(PlanOffer.plan_id == plan.id))
        if count >= MAX_OFFERS:
            return refuse({ 'term': gettext('A study plan has at most %(count)d offers.',
                count=MAX_OFFERS) })
        if plan.start_date() is None:
            return refuse({ 'term': gettext('The plan is in preparation. Write since when it is in'
                ' force before offering its courses.') })
        return OfferController.save(PlanOffer(plan=plan, plan_id=plan.id))

    @staticmethod
    def edit_offer(offer_id: int):
        """ Change the offer of the given id """
        return OfferController.save(find_for_change(PlanOffer, offer_id)[0])

    @staticmethod
    def save(offer: PlanOffer):
        """ Store the data of the form in the offer, new or not, and answer the table of the offers
        of the unit, or the errors of the form """
        form = OfferForm()
        if form.validate_on_submit():
            form.check(offer)
        if form.errors:
            return refuse_form(form)
        is_new, old_values = offer.id is None, offer.values()
        form.populate_obj(offer)
        db.session.add(offer)
        db.session.commit()
        if is_new:
            OfferController.log(offer, 'add', plan_id=offer.plan_id, **offer.values())
        elif changes := changed_values(old_values, offer.values()):
            OfferController.log(offer, 'update', changes=changes)
        return flask.render_template('offers.html', it=offer_tab(UnitViewer(offer.unit)))

    @staticmethod
    def publish_offer(offer_id: int):
        """ Publish the offer of the given id (published=1), or take it back to its preparation
        (published=0) """
        offer, _ = find_for_change(PlanOffer, offer_id)
        value = flask.request.form.get('published')
        if value not in ('0', '1'):
            flask.abort(400)
        is_published = value == '1'
        # Twice, e.g. a double click, changes nothing
        if offer.is_published() != is_published:
            offer.publish(is_published)
            db.session.commit()
            OfferController.log(offer, 'publish' if is_published else 'unpublish')
        names = { 'offer': offer.term_name(), 'plan': offer.plan.code }
        message = gettext('Offer %(offer)s of plan %(plan)s published.', **names) if is_published \
            else gettext('Offer %(offer)s of plan %(plan)s is in preparation again.', **names)
        flask.flash(message, 'success')
        return flask.redirect(flask.url_for('get_unit', unit_id=offer.unit.id, offer=offer.id,
            _anchor='offer'))

    @staticmethod
    def delete_offer(offer_id: int):
        """ Delete the offer of the given id """
        offer, _ = find_for_change(PlanOffer, offer_id)
        unit_id, values = offer.unit.id, { 'plan_id': offer.plan_id, **offer.values() }
        message = gettext('Offer %(offer)s of plan %(plan)s deleted.', offer=offer.term_name(),
            plan=offer.plan.code)
        db.session.delete(offer)
        db.session.commit()
        log_event('plan_offer', { 'action': 'delete', 'offer_id': offer_id, **values })
        flask.flash(message, 'warning')
        return flask.redirect(flask.url_for('get_unit', unit_id=unit_id, _anchor='offer'))

    @staticmethod
    def log(offer: PlanOffer, action: str, **data):
        """ Log a change of the offer """
        log_event('plan_offer', { 'action': action, 'offer_id': offer.id, **data })
