""" The pages where a professor opens a section that an academic unit assigned to them in an offer
(offers/assigned_sections.py): they choose one of their prepared courses, and fill the form of the
section, whose fields that the unit decided are read only. The section is theirs from then on, as
the ones that they offer by themselves. See "Opening a section of an offer" in
design/readme.adoc """
import re

import flask
from flask_babel import gettext

from courses.assessment_scheme import AssessmentScheme
from courses.course_controller import CourseController
from courses.course_section import MAX_SECTIONS_PER_COURSE, CourseSection
from courses.repo_course import RepoCourse
from courses.section_controller import (SectionController, SectionForm, are_free, finish_offer,
    first_weights, new_section_page)
from offers.offered_course import OfferedSection
from users import User, has_role

def bare_code(code: str) -> str:
    """ Return the letters and digits of the code of a course, so CI-0112 is CI0112 """
    return re.sub(r'[\W_]', '', code).casefold()

class AssignedSectionController:
    """ Opens the sections of the offers with the courses of their professors """

    @staticmethod
    def choose(section_id: int):
        """ Show the prepared courses of the professor, the ones with the code of the course of the
        section first, to open it with one of them """
        section = AssignedSectionController.find(section_id)
        if section is None:
            return AssignedSectionController.go_home()
        code = bare_code(section.offered_course.code)
        entries = CourseController.prepared_entries(RepoCourse.prepared_by(User.logged_id()))
        for entry in entries:
            entry['is_suggested'] = bare_code(entry['repo_course'].name) == code
        # The sort keeps the order of the others
        entries.sort(key=lambda entry: not entry['is_suggested'])
        return flask.render_template('section_offer.html', it={
            'title': gettext('Offer section %(number)s of %(name)s',
                number=section.padded_number(), name=section.offered_course.code),
            'user': flask.session.get('user'),
            'section': section,
            'courses': entries,
            'breadcrumbs': [{ 'href': flask.url_for('get_index', _anchor='taught_courses'),
                'text': section.offered_course.code }],
        })

    @staticmethod
    def offer(section_id: int, name: str):
        """ Show the form of the section with the prepared course of the given name, and open the
        section with that course, in the version of the last pull of its repo """
        repo_course = SectionController.own_course(RepoCourse.find(name))
        if repo_course.hidden:
            flask.abort(404)
        if flask.request.method == 'POST':
            CourseSection.lock(section_id)
        section = AssignedSectionController.find(section_id)
        if section is None:
            return AssignedSectionController.go_home()
        form = SectionForm(obj=section)
        form.edit_one(locked=False, offered=True)
        if form.validate_on_submit():
            if CourseSection.count(repo_course.id) >= MAX_SECTIONS_PER_COURSE:
                flask.flash(gettext('The course %(name)s has too many sections.', name=name),
                    'error')
                return AssignedSectionController.go_home()
            if (are_free(form, repo_course, section, [section.number])
                    and SectionController.prepare(repo_course, repo_course.commit)):
                weights = first_weights(repo_course)
                section.open_with(repo_course,
                    AssessmentScheme(course_id=repo_course.id, weights=weights))
                form.store_in(section, section.number)
                if SectionController.save(form):
                    return finish_offer(repo_course, [section])
        return new_section_page(form, repo_course, section)

    @staticmethod
    def find(section_id: int) -> CourseSection | None:
        """ Return the section of the given id, or None, after telling it, if a professor opened it
        already. Stop the request with 403 if the user is not a professor, or with 404 if the
        section is not assigned to them, as if it did not exist """
        user_id = User.logged_id()
        if not has_role('professor'):
            flask.abort(403)
        section = OfferedSection.find(section_id)
        if (section is None or user_id not in section.professor_ids
                or not section.offer.is_published()):
            flask.abort(404)
        if section.course_id is None:
            return section
        flask.flash(gettext('Section %(number)s of %(name)s was already offered.',
            number=section.padded_number(), name=section.offered_course.code), 'info')
        return None

    @staticmethod
    def go_home():
        """ Go to the sections that the professor teaches """
        return flask.redirect(flask.url_for('get_index', _anchor='taught_courses'))
