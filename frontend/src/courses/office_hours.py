""" The office hours of the professors of a section: when and where each one receives its students,
which each professor writes for themselves in the Settings tab of its page, also when somebody
coordinates the course. See "Professors of a section" in design/readme.adoc """
import flask
from flask_babel import gettext

from activity_log import log_event
from courses.course_section import section_code
from courses.offered_section import OfficeHours
from courses.office_hours_form import OfficeHoursForm
from courses.section_controller import SectionController
from courses.section_form import SectionForm
from courses.section_team import SectionTeam
from db import db
from users import User

class OfficeHoursController:
    """ Changes the office hours of the logged professor """

    @staticmethod
    def save(section_id: int):
        """ Store the office hours of the form in the section of the given id, which the logged
        professor teaches, and go back to them, or show their errors in the page """
        # Its unit may be changing its professors
        team = SectionTeam.find(section_id, to_change=True)
        section = team.section
        if not team.teaches:
            flask.abort(403)
        form, link = OfficeHoursForm(), section.professor_link(User.logged_id())
        if not form.validate_on_submit():
            return SectionController.render(SectionForm.of_team(team, sent=False), section,
                tab='settings', office_form=form)
        times = [hours.times() for hours in link.office_hours]
        if (times, link.office_place) != (form.times, form.office_place.data):
            link.office_hours = [OfficeHours(day=day, start_time=start, end_time=end)
                for day, start, end in form.times]
            link.office_place = form.office_place.data
            db.session.commit()
            log_event('office_hours', { 'section_id': section.id, 'hours': sum(
                (end.hour - start.hour) + (end.minute - start.minute) / 60
                for _, start, end in form.times) }, course=section.course_name,
                section_code=section_code(section))
        flask.flash(gettext('Your office hours were saved.'), 'success')
        return flask.redirect(flask.url_for('get_section', section_id=section.id,
            _anchor='office_hours_form'))
