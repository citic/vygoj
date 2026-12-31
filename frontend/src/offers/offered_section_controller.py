""" The requests that add, take, change, and delete the sections of an offer of courses
(offers/plan_offer.py), for administrators and who heads the unit that offers them, or a unit that
contains it. They come from the courses of an offer, which may show sections of another one, and
answer them again, in the emphasis of the plan that their URL chooses (?emphasis=<id>). See
"Sections of an offer" in design/readme.adoc """
import flask
from flask_babel import gettext, ngettext

from activity_log import log_event
from courses.course_section import CourseSection
from courses.section_assistant import SectionAssistant
from courses.section_repository import join_team, release_version, suggest_modality
from courses.section_roster import is_used
from courses.section_team import lock_teams
from courses.section_work import delete_section
from db import commit_unique, db
from degrees.curriculum import chosen_emphasis
from degrees.plan_course import delete_unused_courses
from offers.degree_search import find_degrees
from offers.offer_controller import offer_view
from offers.offered_course import (OfferedSection, new_section, offered_courses,
    taught_courses)
from offers.offered_section_form import OfferedSectionForm
from offers.plan_offer import MAX_OFFER_SECTIONS, PlanOffer
from offers.section_adoption import adopt, adoptable_sections
from units.unit_change import ask, changed_values, find_for_change, refuse, refuse_form
from units.unit_viewer import UnitViewer

class OfferedSectionController:
    """ Changes the sections of an offer """

    @staticmethod
    def add_section(offer_id: int, course_id: int):
        """ Add a section of the course of the institution of the given id to the offer """
        offer, _ = find_for_change(PlanOffer, offer_id)
        if course_id not in taught_courses(offer.plan):
            flask.abort(404)
        # A wrong one stops the request before the change
        chosen_emphasis(offer.plan)
        if error := OfferedSectionController.limit_error(offer):
            return refuse({ 'number': error })
        return OfferedSectionController.save(new_section(offer, course_id), offer)

    @staticmethod
    def limit_error(offer: PlanOffer) -> str | None:
        """ Return the error of an offer that takes no more sections, or None """
        count = db.session.scalar(db.select(db.func.count()).select_from(CourseSection)
            .where(CourseSection.offer_id == offer.id))
        return gettext('An offer has at most %(count)d sections.', count=MAX_OFFER_SECTIONS) \
            if count >= MAX_OFFER_SECTIONS else None

    @staticmethod
    def adopt_section(offer_id: int, section_id: int):
        """ Take into the offer the section of the given id, which a professor offers by themselves
        (adoptable_sections()), and answer the courses of the offer. Only a published offer takes
        it, because the students of a section of an offer in preparation do not find it """
        find_for_change(PlanOffer, offer_id)
        # Its professor may be changing its unit, or a student enrolling, so read it after them
        CourseSection.lock(section_id)
        db.session.expire_all()
        offer = PlanOffer.find(offer_id)
        # A wrong one stops the request before the change
        chosen_emphasis(offer.plan)
        if not offer.is_published():
            return refuse({ 'section': gettext('Publish the offer before you add the sections of'
                ' the professors, so their students do not lose them.') })
        adoptable = next((adoptable for adoptable in adoptable_sections(offer)
            if adoptable.section.id == section_id), None)
        if adoptable is None:
            return refuse({ 'section': gettext('This section can no longer be added to the offer,'
                ' because something changed meanwhile. Reload the page.') })
        if error := OfferedSectionController.limit_error(offer):
            return refuse({ 'section': error })
        section, code = adoptable.section, adoptable.course.code
        number = section.padded_number()
        adopt(adoptable, offer)
        if not commit_unique():
            # The repo of the professor names the course in another way, so nothing stopped it
            return refuse({ 'section': gettext('%(name)s already has a section %(number)s in the'
                ' offer. Change the number of that one first.', name=code, number=number) })
        OfferedSection.log(section, 'adopt', offer_id=offer.id, **OfferedSection.values(section))
        return OfferedSectionController.answer(offer)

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
        # A professor may be configuring it, so read it again after them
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
        offer that shows it, or the errors of the form. If the form removes professors of a section
        that one of them configured, ask first (remove=1): it goes on with its settings and
        students, and they lose their access to it """
        form = OfferedSectionForm()
        if form.validate_on_submit():
            form.check(section)
        if form.errors:
            return refuse_form(form)
        is_new = section.id is None
        old_values = None if is_new else OfferedSection.values(section)
        removed = form.removed_professors(section)
        if removed and flask.request.form.get('remove') != '1':
            return ask(OfferedSectionController.removal_question(section, removed,
                bool(form.professor_ids.data)), { 'remove': '1' })
        section.number, section.virtuality = form.number.data, form.virtuality.data
        section.room, section.lesson_times = form.room.data, form.lesson_times
        section.professor_ids = form.professor_ids.data
        section.reserved_degrees = find_degrees(form.degree_ids.data)
        if is_new:
            # The coordinator of the course may be configuring the others
            lock_teams([section.offered_course_id], section)
            join_team(section)
        db.session.add(section)
        if not is_new:
            suggest_modality(section)
            SectionAssistant.refresh(section)
        if not commit_unique():
            # The units are locked, but not the users nor the sections that their professors change
            return refuse({ 'number': gettext('The section could not be saved, because something'
                ' changed meanwhile. Reload the page and try again.') })
        if is_new:
            OfferedSection.log(section, 'add', offer_id=section.offer_id,
                **OfferedSection.values(section))
        elif changes := changed_values(old_values, OfferedSection.values(section)):
            OfferedSection.log(section, 'update', changes=changes)
        return OfferedSectionController.answer(offer)

    @staticmethod
    def removal_question(section: CourseSection, removed: list, has_others: bool) -> str:
        """ Return the question that the unit accepts to remove the given professors (User) from
        the section, which one of them configured, whether or not it has others then """
        names = ', '.join(user.fullname or user.username for user in removed)
        question = ngettext('Section %(number)s of %(course)s is already configured. %(names)s will'
            ' not see it nor its students anymore.', 'Section %(number)s of %(course)s is already'
            ' configured. %(names)s will not see it nor its students anymore.', len(removed),
            number=section.padded_number(), course=section.offered_course.code, names=names)
        rest = (gettext('The students, their grades, and the settings of the section stay for its'
            ' other professors. Continue?') if has_others else gettext('The students, their grades,'
            ' and the settings of the section stay, but nobody attends them until you choose'
            ' another professor. Continue?'))
        return f'{question} {rest}'

    @staticmethod
    def delete_section(offer_id: int, section_id: int):
        """ Delete the section of the given id, and answer the courses of the offer of the given id,
        which shows it, unless it has or had students (is_used()). A course that left every plan
        goes with its last section """
        section, offer = OfferedSectionController.find(offer_id, section_id)
        if is_used(section):
            return refuse({ 'section': gettext('Section %(number)s of %(name)s has or had students,'
                ' so it stays in the offer. Who manages the unit may archive it in the page of its'
                ' sections.', number=section.padded_number(), name=section.offered_course.code) })
        repo_course, commit = section.course, section.commit
        institution_id = section.offered_course.institution_id
        values = { 'offer_id': section.offer_id, 'course_code': section.offered_course.code,
            **OfferedSection.values(section) }
        delete_section(section)
        delete_unused_courses(institution_id)
        db.session.commit()
        release_version(repo_course, commit)
        log_event('offered_section', { 'action': 'delete', 'section_id': section_id, **values })
        return OfferedSectionController.answer(offer)
