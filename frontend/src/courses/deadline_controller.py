""" The changes of the deadlines of the contents of a course in a section, which its professor types
in the Deadline column of the course page (static/js/course/deadline-editor.js, #214) """
import flask
from flask_babel import gettext

from activity_log import log_event
from courses.course_contents import numbered_contents
from courses.course_controller import CourseController
from courses.course_section import section_code
from courses.material_dates import CourseDates
from courses.section_controller import SectionController
from courses.section_deadline import SectionDeadline, accepts_deadline, check_deadline

class DeadlineController:
    """ The route of the deadlines by hand of a section (main.py) """

    @staticmethod
    def save(section_id: int):
        """ Set the deadline by hand of the material of the JSON body (check_deadline()) in the
        section, or remove it if null, and answer the cells of the Deadline column of the material,
        of the ones inside it, which may take its deadline, and of the sections that contain it,
        which follow their last activity, as an HTML fragment. Answer 400 if
        the deadline is not valid, and 404 if the version of the course of the section does not
        have the material. A change that changes nothing is not logged """
        section = SectionController.own_section(section_id)
        try:
            name, deadline = check_deadline(flask.request.get_json(silent=True))
        except ValueError:
            return { 'error': gettext('The deadline is not valid.') }, 400
        course = CourseController.load_course(section.course, section)
        contents = list(numbered_contents(course.contents if course else []))
        number, material = next(((number, material) for number, material in contents
            if material.name == name and accepts_deadline(material)), (None, None))
        if material is None:
            flask.abort(404)
        dates = CourseDates(course, section)
        start = dates.moments(material).start
        if deadline and start and deadline < start:
            return { 'error': gettext('The deadline must be after the date when it opens.') }, 400
        previous = dates.deadlines.get(name)
        if deadline != previous:
            SectionDeadline.store(section.id, name, deadline)
            log_event('section_deadline', { 'section_id': section.id,
                'deadline': [moment and moment.isoformat() for moment in (previous, deadline)] },
                course=course.name, section_code=section_code(section), material=name,
                type=material.type)
        return flask.render_template('deadline_cells.html', it={
            'materials': [(other, item) for other, item in contents
                if f'{other}.'.startswith(f'{number}.') or number.startswith(f'{other}.')],
            'dates': CourseDates(course, section),
            'plan': CourseDates(course, None),
            'edits_deadlines': True,
        })
