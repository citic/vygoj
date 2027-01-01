""" The requests that add, change, publish, and delete the offers of the study plans of an academic
unit (offers/plan_offer.py), for administrators and who heads the unit, or a unit that contains it,
and what the Offer tab of the page of the unit shows (units/unit_page.py). See "Offers of courses"
in design/readme.adoc """
import flask
from flask_babel import gettext

from activity_log import log_event
from courses.course_section import DURATIONS, CourseSection
from courses.offered_section import MAX_SECTION_PROFESSORS, VIRTUALITIES
from courses.rubric import delete_unused_schemes
from courses.section_audience import MAX_RESERVED_DEGREES
from courses.section_repository import release_version
from courses.section_roster import is_used
from courses.section_schedule import day_names
from courses.section_work import delete_section
from db import commit_unique, db
from degrees.curriculum import Curriculum
from degrees.degree import PLAN_STATES, StudyPlan, degrees_of
from degrees.plan_course import delete_unused_courses
from offers.coordinator_form import CoordinatorForm, coordinator_values
from offers.degree_search import degree_view
from offers.offer_copy import OfferCopy
from offers.offer_form import FreeOfferForm, OfferForm, form_of
from offers.offered_course import (move_teams, next_numbers, offered_courses, other_courses,
    own_teams, taught_courses)
from offers.offered_section_form import OfferedSectionForm, form_values
from offers.plan_offer import (MAX_OFFER_SECTIONS, MAX_OFFERS, OFFER_STATES, PlanOffer,
    first_values, offers_of)
from offers.professor_search import professor_view
from offers.week_schedule import week_schedule
from outlines.course_outline import term_day
from syllabi.syllabus_reader import SyllabusReader
from units.unit_change import changed_values, find_for_change, refuse, refuse_form
from units.unit_viewer import UnitViewer

# Most sections that a message names
MAX_NAMED_SECTIONS = 10

def offer_tab(viewer: UnitViewer) -> dict:
    """ Return what the Offer tab of the page of a unit shows (offer_macros.html) to the user or
    visitor: the study plans that started or will, with the offers that they see, as [(plan, state,
    [PlanOffer])], and the forms only for who changes them, with what the one of a new offer of each
    plan suggests. The others only get the plans that have offers. The forms are empty: the script
    fills them with the values of the row """
    offers = offers_of(viewer.unit)
    plans = [(plan, state, list(filter(viewer.sees_offer, offers.get(plan.id, ()))))
        for degree in degrees_of(viewer.unit) for plan, state in degree.plan_rows()]
    tab = { 'unit': viewer.unit, 'can_edit': viewer.can_edit, 'plan_states': PLAN_STATES,
        'states': OFFER_STATES, 'durations': DURATIONS,
        'plans': [(plan, state, seen) for plan, state, seen in plans
            if seen or viewer.can_edit and state != 'preparation'] }
    if viewer.can_edit:
        tab.update(form=OfferForm(formdata=None), free_form=FreeOfferForm(formdata=None),
            first_values={ plan.id: first_values(plan, seen) for plan, _, seen in tab['plans'] })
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
    return offer_view(offer, viewer)

def offer_view(offer: PlanOffer, viewer: UnitViewer) -> dict:
    """ Return the offer with its courses and sections, which the viewer sees, in a table, in the
    curriculum of the plan, in the emphasis that the URL chooses, and in the schedule of the week,
    and the forms, and the sections and coordinators that they change. A section of a course that
    another plan shares may be of another offer: its unit changes it, and the public sees it once
    that offer is published. The courses of other units (others) are read only for everybody """
    courses = offered_courses(offer)
    curriculum = Curriculum.chosen(offer.plan)
    view = { 'offer': offer, 'courses': courses, 'others': other_courses(offer, courses),
        'virtualities': VIRTUALITIES,
        'can_edit': viewer.can_edit, 'curriculum': curriculum.view(False,
            term_day(offer.year, offer.term)),
        'emphasis_id': curriculum.emphasis and curriculum.emphasis.id }
    if viewer.can_edit:
        sections = [section for offered in courses for section in offered.sections]
        view.update(form=OfferedSectionForm(formdata=None), max_professors=MAX_SECTION_PROFESSORS,
            max_degrees=MAX_RESERVED_DEGREES,
            next_numbers=next_numbers(offer, [offered.course for offered in courses]),
            # What the form of each section that they change starts with, by the id of the section
            changeable={ section.id: { 'values': form_values(section),
                'professors': [professor_view(link.user) for link in section.professor_links],
                'degrees': list(map(degree_view, section.reserved_degrees)) }
                for section in sections if viewer.access.may_add(section.unit) },
            coordinator_form=CoordinatorForm(formdata=None),
            # Whether the form may let the coordinators see the grades of the sections
            gives_grades=offer.unit.institution().coordinators_see_grades,
            # What the form of the coordinator of each course starts with, by the id of the course
            coordinated={ offered.course.id: coordinator_values(offered.team)
                for offered in courses if viewer.access.may_add(offered.course.unit) },
            # The courses with sections that nobody configures: without professors nor coordinator,
            # or out of the team, if the account of their professor was deleted
            unattended=[offered.course.code for offered in courses if any(section.is_self_taught
                and not (offered.coordinator and section.in_team)
                for section in offered.sections)])
    elif not viewer.works_here:
        for offered in courses:
            offered.sections = [section for section in offered.sections
                if section.offer.is_published()]
        view['courses'] = [offered for offered in courses if offered.terms or offered.sections]
    view['offered'] = { offered.course.id: offered for offered in view['courses'] + view['others'] }
    view['coordinators'], view['professors'] = {}, {}
    # Only who manages the unit sees the professors whose names are not public, but not the ones of
    # other units
    for offered_list, sees_all in ((view['courses'], viewer.can_edit), (view['others'], False)):
        for offered in offered_list:
            if offered.coordinator and (sees_all or offered.coordinator.has_public_name()):
                view['coordinators'][offered.course.id] = offered.coordinator
            view['professors'].update({ section.id: [link for link in section.professor_links
                if sees_all or link.user.has_public_name()] for section in offered.sections })
    # The sections whose letters to the students they open, by their ids
    view['letters'] = SyllabusReader().readable([section for offered in view['offered'].values()
        for section in offered.sections])
    view.update(days=day_names(), schedule=week_schedule(curriculum,
        list(view['offered'].values()), view['professors']))
    return view

def section_names(sections: list) -> str:
    """ Return the names of the sections for a message, at most MAX_NAMED_SECTIONS """
    names = [f'{section.offered_course.code} {section.padded_number()}'
        for section in sections[:MAX_NAMED_SECTIONS]]
    return ', '.join(names + (['…'] if len(sections) > MAX_NAMED_SECTIONS else []))

class OfferController:
    """ Changes the offers of the study plans of a unit """

    @staticmethod
    def add_offer(plan_id: int):
        """ Add an offer to the study plan of the given id, in preparation """
        return OfferController.save_new_offer(find_for_change(StudyPlan, plan_id)[0])

    @staticmethod
    def copy_offer(offer_id: int):
        """ Add to the study plan of the offer of the given id another one, in preparation, with its
        sections, as the offer of a term usually starts """
        source, _ = find_for_change(PlanOffer, offer_id)
        return OfferController.save_new_offer(source.plan, source)

    @staticmethod
    def save_new_offer(plan: StudyPlan, source: PlanOffer | None = None):
        """ Store a new offer of the study plan, with the data of the form, and with the sections of
        the source, if any """
        count = db.session.scalar(db.select(db.func.count()).select_from(PlanOffer)
            .where(PlanOffer.plan_id == plan.id))
        if count >= MAX_OFFERS:
            return refuse({ 'term': gettext('A study plan has at most %(count)d offers.',
                count=MAX_OFFERS) })
        if plan.start_date() is None:
            return refuse({ 'term': gettext('The plan is in preparation. Write since when it is in'
                ' force before offering its courses.') })
        return OfferController.save(PlanOffer(plan=plan, plan_id=plan.id), source)

    @staticmethod
    def edit_offer(offer_id: int):
        """ Change the offer of the given id """
        return OfferController.save(find_for_change(PlanOffer, offer_id)[0])

    @staticmethod
    def save(offer: PlanOffer, source: PlanOffer | None = None):
        """ Store the data of the form in the offer, new or not, and answer the table of the offers
        of the unit, or the errors of the form. A new offer takes the sections of the source, if
        any """
        form = form_of(offer)
        if form.validate_on_submit():
            form.check(offer)
        if form.errors:
            return refuse_form(form)
        is_new, old_values = offer.id is None, offer.values()
        teams = [] if is_new else own_teams(offer)
        form.store_in(offer)
        copy = OfferCopy(source, offer) if source else None
        if copy and len(copy.sections) > MAX_OFFER_SECTIONS:
            return refuse({ 'term': gettext('An offer has at most %(count)d sections.',
                count=MAX_OFFER_SECTIONS) })
        db.session.add(offer)
        # Its sections follow it, until a professor configures them
        db.session.flush()
        db.session.execute(db.update(CourseSection).values(offer.section_dates())
            .where(CourseSection.offer_id == offer.id, CourseSection.configured.is_(False)))
        if copy:
            copy.add()
        move_teams(teams, offer)
        if not commit_unique():
            # The units are locked, but not the users, e.g. a professor of a copied section
            return refuse({ 'term': gettext('The offer could not be saved, because something'
                ' changed meanwhile. Reload the page and try again.') })
        if is_new:
            origin = { 'source_offer_id': source.id, 'sections': len(copy.sections) } \
                if copy else {}
            OfferController.log(offer, 'add', plan_id=offer.plan_id, **offer.values(), **origin)
        elif changes := changed_values(old_values, offer.values()):
            OfferController.log(offer, 'update', changes=changes)
        return flask.render_template('offers.html', it=offer_tab(UnitViewer(offer.unit)),
            message=copy and copy.message())

    @staticmethod
    def publish_offer(offer_id: int):
        """ Publish the offer of the given id (published=1), so its sections exist for their
        professors and students, or take it back to its preparation (published=0), unless a section
        has or had students, who would lose it """
        offer, _ = find_for_change(PlanOffer, offer_id)
        value = flask.request.form.get('published')
        if value not in ('0', '1'):
            flask.abort(400)
        is_published = value == '1'
        used = [] if is_published else [section for section in OfferController.lock_sections(offer)
            if is_used(section)]
        if used:
            db.session.rollback()
            flask.flash(gettext('Offer %(offer)s of plan %(plan)s goes on published, because these'
                ' sections have or had students: %(sections)s.', offer=offer.term_name(),
                plan=offer.plan.code, sections=section_names(used)), 'error')
            return OfferController.go_to(offer.unit.id, offer=offer.id)
        # Twice, e.g. a double click, changes nothing
        if offer.is_published() != is_published:
            offer.publish(is_published)
            db.session.commit()
            OfferController.log(offer, 'publish' if is_published else 'unpublish')
        names = { 'offer': offer.term_name(), 'plan': offer.plan.code }
        message = gettext('Offer %(offer)s of plan %(plan)s published.', **names) if is_published \
            else gettext('Offer %(offer)s of plan %(plan)s is in preparation again.', **names)
        flask.flash(message, 'success')
        return OfferController.go_to(offer.unit.id, offer=offer.id)

    @staticmethod
    def go_to(unit_id: int, **params):
        """ Go to the Offer tab of the page of the unit """
        return flask.redirect(flask.url_for('get_unit', unit_id=unit_id, _anchor='offer',
            **params))

    @staticmethod
    def delete_offer(offer_id: int):
        """ Delete the offer of the given id with its sections and the coordinators of its courses,
        but the ones of the courses that another offer has in the term, which go on in it. An offer
        whose other sections have or had students is not deleted """
        offer, _ = find_for_change(PlanOffer, offer_id)
        unit_id, institution_id = offer.unit.id, offer.unit.institution().id
        names = { 'offer': offer.term_name(), 'plan': offer.plan.code }
        moved, others = OfferController.split_sections(offer)
        used = [section for section in others if is_used(section)]
        if used:
            db.session.rollback()
            flask.flash(gettext('Offer %(offer)s of plan %(plan)s was not deleted, because these'
                ' sections have or had students: %(sections)s.', **names,
                sections=section_names(used)), 'error')
            return OfferController.go_to(unit_id, offer=offer_id)
        for team in own_teams(offer):
            db.session.delete(team)
        values = { 'plan_id': offer.plan_id, **offer.values(), 'sections': len(others) }
        for section, other in moved:
            section.offer = other
        shown = [(section.course, section.commit) for section in others]
        for section in others:
            delete_section(section)
        db.session.delete(offer)
        # The ones of its teams, also of the ones that had no sections anymore
        delete_unused_schemes()
        delete_unused_courses(institution_id)
        db.session.commit()
        for repo_course, commit in shown:
            release_version(repo_course, commit)
        log_event('plan_offer', { 'action': 'delete', 'offer_id': offer_id, **values })
        flask.flash(gettext('Offer %(offer)s of plan %(plan)s deleted.', **names), 'warning')
        return OfferController.go_to(unit_id)

    @staticmethod
    def lock_sections(offer: PlanOffer) -> list:
        """ Return the sections of the offer, read after the requests that change them, or that
        enroll their students, which wait until this one ends """
        return db.session.scalars(db.select(CourseSection)
            .where(CourseSection.offer_id == offer.id).order_by(CourseSection.id)
            .with_for_update().execution_options(populate_existing=True)).all()

    @staticmethod
    def split_sections(offer: PlanOffer) -> tuple:
        """ Return the sections of the offer that go on in another one of the unit in the term that
        has their course, as [(section, offer)], and the other ones, which are deleted with it """
        others = [(other, taught_courses(other.plan)) for plan_offers in offers_of(offer.unit)
            .values() for other in plan_offers if other.id != offer.id
            and (other.year, other.term, other.kind) == (offer.year, offer.term, offer.kind)]
        moved, alone = [], []
        for section in OfferController.lock_sections(offer):
            other = next((other for other, courses in others
                if section.offered_course_id in courses), None)
            if other is None:
                alone.append(section)
            else:
                moved.append((section, other))
        return moved, alone

    @staticmethod
    def log(offer: PlanOffer, action: str, **data):
        """ Log a change of the offer """
        log_event('plan_offer', { 'action': action, 'offer_id': offer.id, **data })
