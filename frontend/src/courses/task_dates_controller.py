""" The change of the dates of the assessment tasks of a section (courses/task_dates.py), which its
professors write in the Others tab of its page. See "Dates of the tasks" in design/readme.adoc """
import flask
from flask_babel import gettext

from activity_log import log_event
from courses.course_section import CourseSection, section_code
from courses.section_controller import SectionController
from courses.section_form import SectionForm
from courses.section_team import SectionTeam
from courses.task_dates import TaskDates, TaskTimes
from courses.task_dates_form import TaskDatesForm
from db import db

class TaskDatesController:
    """ Changes the dates of the tasks of a section """

    @staticmethod
    def save(section_id: int):
        """ Store the dates of the form in the section of the given id, which the logged professor
        teaches, also when somebody else coordinates its course, and go back to them, or show their
        errors in the page """
        # Who coordinates the course may be changing its components
        team = SectionTeam.find(section_id, to_change=True)
        if not team.teaches:
            flask.abort(403)
        form = TaskDatesForm(team.section, flask.request.form)
        if form.errors:
            return SectionController.render(SectionForm.of_team(team, sent=False), team.section,
                tab='others', task_dates=form)
        TaskDatesController.store(team.section, form.dates)
        flask.flash(gettext('The dates of the tasks were saved.'), 'success')
        return flask.redirect(flask.url_for('get_section', section_id=section_id,
            _anchor='task_dates'))

    @staticmethod
    def store(section: CourseSection, dates: dict):
        """ Store the dates of the tasks that changed in the section (TaskDates.of_section()), and
        log them before and after, so a professor may check the claim of a student """
        stored = TaskDates.of_section(section.id)
        changed = { key: times for key, times in dates.items()
            if times != stored.get(key, TaskTimes()) }
        if not changed:
            return
        # The commit expires the section
        course, code, data = section.course_name, section_code(section), {
            'section_id': section.id, 'tasks': { f'{component_id}.{number}': [
                stored.get((component_id, number), TaskTimes()).iso(), times.iso()]
                for (component_id, number), times in changed.items() } }
        TaskDates.store(section.id, changed)
        db.session.commit()
        log_event('task_dates', data, course=course, section_code=code)
