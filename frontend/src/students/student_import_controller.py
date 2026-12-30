""" The import of the students of a study plan from a file (students/student_import.py), for who
manages the unit: the page of the unit sends the file, the user sees who would be new in the plan,
who would move from another one, and whose data would change, or the errors of the file, and
confirms it. Nothing is stored before """
import flask
from flask_babel import gettext, ngettext

from degrees.degree import StudyPlan
from students.student_import import (CHANGED, EXISTS, MOVED, NEW, StudentImport,
    read_students)
from table_file import TableFileError, is_confirmed, sent_text
from units.unit_change import find_for_change
from units.unit_controller import UnitController

class StudentImportController:
    """ Imports the students of a study plan """

    @staticmethod
    def import_students(plan_id: int):
        """ Show the students of the file of the form, or store them in the plan of the given id if
        the user confirmed it (confirm=1), with the text of the file that the page showed """
        plan, _ = find_for_change(StudyPlan, plan_id)
        page_url = flask.url_for('get_unit', unit_id=plan.unit.id, students=plan.id,
            _anchor='students')
        try:
            if not plan.is_career:
                raise TableFileError(gettext('Only the study plans of the degrees that students'
                    ' complete have students.'))
            text = sent_text('students')[0]
            students = StudentImport(plan, read_students(text))
            # The students may have changed since the page showed them
            if not is_confirmed() or students.errors or not students.count_changes():
                return StudentImportController.render(students, text, page_url)
            new, moved, changed = (len(students.with_state(state))
                for state in (NEW, MOVED, CHANGED))
            if not students.store():
                raise TableFileError(gettext('The students could not be imported, because something'
                    ' changed meanwhile. Import the file again.'))
        except TableFileError as error:
            flask.flash(str(error), 'error')
            return flask.redirect(page_url)
        StudentImportController.tell_changes(new, moved, changed)
        return flask.redirect(page_url)

    @staticmethod
    def tell_changes(new: int, moved: int, changed: int):
        """ Tell the user how many students the import added, moved from another plan, and changed
        """
        if new:
            flask.flash(ngettext('%(num)d student imported.', '%(num)d students imported.', new),
                'success')
        if moved:
            flask.flash(ngettext('%(num)d student moved to this plan.',
                '%(num)d students moved to this plan.', moved), 'success')
        if changed:
            flask.flash(ngettext('%(num)d student updated.', '%(num)d students updated.', changed),
                'success')

    @staticmethod
    def render(students: StudentImport, text: str, page_url: str):
        """ Show the students of the file that change something and the button that imports them, or
        its errors """
        plan = students.plan
        return flask.render_template('student_import.html', it={
            'title': gettext('Import the students of plan %(plan)s of %(degree)s', plan=plan.code,
                degree=plan.degree.full_name()),
            'user': flask.session.get('user'),
            'plan': plan,
            'students': students,
            'counts': { state: len(students.with_state(state))
                for state in (NEW, MOVED, CHANGED, EXISTS) },
            'text': text,
            'breadcrumbs': UnitController.unit_links(plan.unit, page_url),
            'back_url': page_url,
        })
