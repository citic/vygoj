""" The letters to the students of the sections: their printable page, and the texts that the
professors write in the Letter tab of the page of a section. See "Letters to the students" in
design/readme.adoc """
import flask
from flask_babel import gettext, ngettext

from activity_log import log_event
from courses.course_section import CourseSection, Enrollment, section_code, section_numbers
from courses.section_controller import SectionController
from courses.section_form import SectionForm
from courses.section_team import SectionTeam
from db import db
from syllabi.section_syllabus import write_syllabus
from syllabi.syllabus_form import SyllabusForm
from syllabi.syllabus_page import Syllabus
from syllabi.syllabus_reader import SyllabusReader
from units.unit_logo import logo_src, logo_unit
from users import require_login

class SyllabusController:
    """ Shows and changes the letters """

    @staticmethod
    def get_syllabus(section_id: int):
        """ Show the letter of the section of the given id to who may open it (SyllabusReader). The
        others get the same answer as for a section that does not exist """
        require_login()
        section, reader = CourseSection.find(section_id), SyllabusReader()
        if section is None or section.id not in reader.readable([section]):
            flask.abort(404)
        syllabus = Syllabus(section, bool(reader.belongs([section])))
        course, institution = section.offered_course, section.unit.institution()
        unit_logo = logo_unit(section.unit)
        name = f'{course.code} {course.name}'
        return flask.render_template('syllabus.html', it={
            # Browsers suggest it as the name of the PDF file
            'title': gettext('Letter to the students of %(course)s, section %(number)s',
                course=name, number=section.padded_number()),
            'user': flask.session.get('user'),
            'section': section,
            'course': course,
            'syllabus': syllabus,
            'institution': institution,
            'institution_logo': institution if logo_src(institution) else None,
            # The one of the institution has its own place
            'unit_logo': unit_logo if unit_logo is not institution else None,
            # The units that contain the one that offers the section, and it, but the institution
            'units': section.unit.path()[1:],
            'breadcrumbs': SyllabusController.breadcrumbs(section),
        })

    @staticmethod
    def breadcrumbs(section: CourseSection) -> list:
        """ Return the path to the letter: the page of the section for who works in it, the course
        for its students, or else the home page, where the others enroll """
        team, name = SectionTeam(section), section.course_name
        if team.teaches or team.coordinates:
            url = flask.url_for('get_section', section_id=section.id, _anchor='letter')
        elif Enrollment.exists(section, team.user_id):
            url = flask.url_for('get_course', name=name)
        else:
            url = flask.url_for('get_index')
        return [{ 'href': url, 'text': name }]

    @staticmethod
    def save(section_id: int):
        """ Store the texts of the form in the letter of the section of the given id, or in the ones
        of its team, for who configures it, and go back to them, or show their errors in the page.
        The log tells which sections changed, not the texts """
        team = SectionTeam.find(section_id, to_change=True)
        if not team.may_configure:
            flask.abort(403)
        form = SyllabusForm.of_team(team, sent=True)
        if not form.validate_on_submit():
            return SectionController.render(SectionForm.of_team(team, sent=False), team.section,
                tab='letter', syllabus_form=form)
        changed = write_syllabus(team.sections, form.texts(), team.user_id)
        db.session.commit()
        for section in changed:
            log_event('section_syllabus', { 'section_id': section.id, 'own_references':
                section.syllabus.own_references is not None, **team.log_values() },
                course=section.course_name, section_code=section_code(section))
        shown = team.shown_sections
        flask.flash(ngettext('The letter to the students of section %(numbers)s was saved.',
            'The letters to the students of sections %(numbers)s were saved.', len(shown),
            numbers=section_numbers(shown)), 'success')
        return flask.redirect(flask.url_for('get_section', section_id=team.section.id,
            _anchor='letter'))
