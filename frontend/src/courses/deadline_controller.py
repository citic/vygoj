""" The changes of the deadlines of the contents of a course in a section, which its professor types
in the Deadline column of the course page (static/js/course/deadline-editor.js, #214), alone or with
the ones that follow it (courses/deadline_shift.py, #235) """
import flask
from flask_babel import gettext

from activity_log import log_event
from courses.course_contents import numbered_contents
from courses.course_controller import CourseController
from courses.course_section import CourseSection, section_code
from courses.deadline_shift import DeadlineError, changed_dates
from courses.material_dates import CourseDates
from courses.section_controller import SectionController
from courses.section_deadline import SectionDeadline, accepts_deadline, check_deadline
from db import db

class DeadlineController:
    """ The route of the deadlines by hand of a section (main.py) """

    @staticmethod
    def save(section_id: int):
        """ Set the deadline by hand of the material of the JSON body (check_deadline()) in the
        section, or remove its dates by hand if null, and shift the ones that follow it if asked to.
        Answer the cells of the Deadline column of the material, of the ones inside it, which may
        take its deadline, of the sections that contain it, which follow their last activity, and of
        the others that changed, as an HTML fragment. Answer 400 if the change is not valid, and
        404 if the version of the course of the section does not have the material. A change that
        changes nothing is not logged """
        section = SectionController.own_section(section_id)
        try:
            change = check_deadline(flask.request.get_json(silent=True))
        except ValueError:
            return { 'error': gettext('The deadline is not valid.') }, 400
        course = CourseController.load_course(section.course, section)
        contents = list(numbered_contents(course.contents if course else []))
        number, material = next(((number, material) for number, material in contents
            if material.name == change.material and accepts_deadline(material)), (None, None))
        if material is None:
            flask.abort(404)
        # Two changes at the same time go one after the other, so none shifts the dates that the
        # other one replaces. Students enroll meanwhile
        db.session.execute(db.select(CourseSection.id).where(CourseSection.id == section.id)
            .with_for_update(key_share=True))
        dates = CourseDates(course, section)
        try:
            new_dates = changed_dates(dates, material, change)
        except DeadlineError as error:
            return { 'error': str(error) }, 400
        code = section_code(section)
        if new_dates is not dates:
            SectionDeadline.store(section.id, DeadlineController.changes(dates, new_dates))
            log_event('section_deadline', { 'section_id': section.id,
                **DeadlineController.log_data(dates, new_dates, material, change.shift_days) },
                course=course.name, section_code=code, material=material.name, type=material.type)
        return flask.render_template('deadline_cells.html', it={
            'materials': [(other, item) for other, item in contents
                if f'{other}.'.startswith(f'{number}.') or number.startswith(f'{other}.')
                    or dates.shown(item) != new_dates.shown(item)],
            'dates': new_dates,
            'plan': CourseDates(course, None),
            'edits_deadlines': True,
        })

    @staticmethod
    def changes(dates: CourseDates, new_dates: CourseDates) -> dict:
        """ Return the new dates by hand of the materials whose dates by hand change, as {name:
        (start, deadline)}, None the automatic ones """
        def by_hand(source: CourseDates, name: str) -> tuple:
            return source.starts.get(name), source.deadlines.get(name)
        names = { **dates.starts, **dates.deadlines, **new_dates.starts, **new_dates.deadlines }
        return { name: by_hand(new_dates, name) for name in names
            if by_hand(new_dates, name) != by_hand(dates, name) }

    @staticmethod
    def log_data(dates: CourseDates, new_dates: CourseDates, material, shift_days: int) -> dict:
        """ Return the fields of the event of the change of the material: its dates by hand before
        and after, null the automatic ones, and the ones of each problem and page that shifted, by
        hand or not, so a professor may check the claim of a student """
        def texts(*moments) -> list:
            return [moment and moment.isoformat() for moment in moments]
        name = material.name
        data = { 'deadline': texts(dates.deadlines.get(name), new_dates.deadlines.get(name)) }
        if dates.starts.get(name) != new_dates.starts.get(name):
            data['start'] = texts(dates.starts.get(name), new_dates.starts.get(name))
        if not shift_days:
            return data
        shifted = {}
        for _, item in numbered_contents(dates.course.contents):
            old, new = dates.moments(item), new_dates.moments(item)
            if item.type != 'section' and item is not material and old != new:
                shifted[item.name] = { field: texts(*moments) for field, moments in (
                    ('start', (old.start, new.start)),
                    ('deadline', (old.last_minute, new.last_minute)))
                    if moments[0] != moments[1] }
        return { **data, 'shift_days': shift_days, 'shifted': shifted }
