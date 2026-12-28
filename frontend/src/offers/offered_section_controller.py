""" The requests that add, change, and delete the sections of an offer of courses
(offers/plan_offer.py), for administrators and who heads the unit that offers them, or a unit that
contains it. They come from the courses of an offer, which may show sections of another one, and
answer them again, in the emphasis of the plan that their URL chooses (?emphasis=<id>). See
"Sections of an offer" in design/readme.adoc """
import flask
from flask import current_app as app
from flask_babel import gettext

from activity_log import log_event
from courses.course_section import CourseSection
from courses.section_assistant import SectionAssistant
from db import commit_unique, db
from degrees.curriculum import chosen_emphasis
from degrees.plan_course import delete_unused_courses
from offers.offer_controller import offer_view
from offers.offered_course import OfferedSection, offered_courses, taught_courses
from offers.offered_section_form import OfferedSectionForm
from offers.plan_offer import MAX_OFFER_SECTIONS, PlanOffer
from units.unit_change import ask, changed_values, find_for_change, refuse, refuse_form
from units.unit_viewer import UnitViewer

class OfferedSectionController:
    """ Changes the sections of an offer """

    @staticmethod
    def add_section(offer_id: int, course_id: int):
        """ Add a section of the course of the institution of the given id to the offer. It has the
        institution, unit, and campus of the unit, and the dates of the offer """
        offer, _ = find_for_change(PlanOffer, offer_id)
        offered = taught_courses(offer.plan).get(course_id)
        if offered is None:
            flask.abort(404)
        # A wrong one stops the request before the change
        chosen_emphasis(offer.plan)
        count = db.session.scalar(db.select(db.func.count()).select_from(CourseSection)
            .where(CourseSection.offer_id == offer.id))
        if count >= MAX_OFFER_SECTIONS:
            return refuse({ 'number': gettext('An offer has at most %(count)d sections.',
                count=MAX_OFFER_SECTIONS) })
        unit, (campus, campus_code) = offer.unit, offer.unit.own_campus()
        section = CourseSection(offer_id=offer.id, offered_course_id=offered.course.id,
            year=offer.year, term=offer.term, campus=campus, campus_code=campus_code,
            institution_id=unit.institution().id, modality='regular',
            # An institution that offers degrees by itself is not one of its units
            unit_ids=[unit.id] if unit.parent_id is not None else [],
            currency=app.config['SECTION_CURRENCIES'][0], **offer.section_dates())
        return OfferedSectionController.save(section, offer)

    @staticmethod
    def edit_section(offer_id: int, section_id: int):
        """ Change the section of the given id, which the offer of the given id shows """
        section, offer = OfferedSectionController.find(offer_id, section_id)
        return OfferedSectionController.save(section, offer)

    @staticmethod
    def find(offer_id: int, section_id: int) -> tuple:
        """ Return the section of the given id, which the user may change, and the offer of the
        given id, or stop the request with 404 if the offer does not show it to the user """
        find_for_change(OfferedSection, section_id)
        # A professor may be opening or deleting it, so read it again after them
        CourseSection.lock(section_id)
        db.session.expire_all()
        section, offer = OfferedSection.find(section_id), PlanOffer.find(offer_id)
        if (section is None or offer is None or not UnitViewer(offer.unit).sees_offer(offer)
                or not any(section in offered.sections for offered in offered_courses(offer))):
            flask.abort(404)
        # A wrong one stops the request before the change
        chosen_emphasis(offer.plan)
        return section, offer

    @staticmethod
    def answer(offer: PlanOffer):
        """ Answer the courses of the offer with their sections, which take the place of the ones of
        the page after a change """
        return flask.render_template('offered_sections.html',
            it=offer_view(offer, UnitViewer(offer.unit)))

    @staticmethod
    def save(section: CourseSection, offer: PlanOffer):
        """ Store the data of the form in the section, new or not, and answer the courses of the
        offer that shows it, or the errors of the form. If the form removes the professor who
        opened the section, ask first (detach=1): it leaves the offer with them and its students,
        and another one, to open, takes its place """
        form = OfferedSectionForm()
        if form.validate_on_submit():
            form.check(section)
        if form.errors:
            return refuse_form(form)
        is_new, detached = section.id is None, {}
        old_values = None if is_new else OfferedSectionController.values(section)
        if form.removes_opener(section):
            if flask.request.form.get('detach') != '1':
                return ask(OfferedSectionController.detach_question(section), { 'detach': '1' })
            detached = { 'detached_section_id': section.id }
            section = section.replace_in_offer()
        section.number, section.virtuality = form.number.data, form.virtuality.data
        section.room, section.lesson_times = form.room.data, form.lesson_times
        section.professor_ids = form.professor_ids.data
        db.session.add(section)
        if section.course_id is not None:
            SectionAssistant.refresh(section)
        if not commit_unique():
            # The units are locked, but not the users nor the sections that their professors change
            return refuse({ 'number': gettext('The section could not be saved, because something'
                ' changed meanwhile. Reload the page and try again.') })
        if is_new:
            OfferedSectionController.log(section, 'add', offer_id=section.offer_id,
                **OfferedSectionController.values(section))
        elif changes := changed_values(old_values, OfferedSectionController.values(section)):
            OfferedSectionController.log(section, 'update', changes=changes, **detached)
        return OfferedSectionController.answer(offer)

    @staticmethod
    def detach_question(section: CourseSection) -> str:
        """ Return the question that the unit accepts to remove the professor who opened the
        section """
        user = section.course.repo.user
        return gettext('%(name)s offered this section with the course %(course)s. If you remove'
            ' them, they keep their section with its students, out of the offer, and this one'
            ' waits for another professor to offer it. Remove them?',
            name=user.fullname or user.username, course=section.course.name)

    @staticmethod
    def delete_section(offer_id: int, section_id: int):
        """ Delete the section of the given id, and answer the courses of the offer of the given id,
        which shows it. A course that left every plan goes with its last section. The section that a
        professor opened only leaves the offer: it stays with them and its students """
        section, offer = OfferedSectionController.find(offer_id, section_id)
        institution_id = section.offered_course.institution_id
        values = { 'offer_id': section.offer_id, 'course_code': section.offered_course.code,
            **OfferedSectionController.values(section) }
        if section.course_id is None:
            db.session.delete(section)
        else:
            values['detached_section_id'] = section.id
            section.leave_offer()
        delete_unused_courses(institution_id)
        db.session.commit()
        log_event('offered_section', { 'action': 'delete', 'section_id': section_id, **values })
        return OfferedSectionController.answer(offer)

    @staticmethod
    def values(section: CourseSection) -> dict:
        """ Return what the unit decided of the section, for the activity log. The lessons do not
        depend on the language, e.g. [[1, '09:00', '12:00']] """
        return { 'number': section.number, 'professor_user_ids': section.professor_ids,
            'lessons': [[day, start.isoformat('minutes'), end.isoformat('minutes')]
                for day, start, end in section.lesson_times],
            'room': section.room, 'virtuality': section.virtuality }

    @staticmethod
    def log(section: CourseSection, action: str, **data):
        """ Log a change of the section """
        log_event('offered_section', { 'action': action, 'section_id': section.id,
            'course_code': section.offered_course.code, **data })
