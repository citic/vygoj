""" The import of the curriculum of a study plan from a file (degrees/plan_import.py), for who
manages the degrees of its unit: the page of the unit sends the file, the user sees the courses that
the plan would have, or the errors of the file, and confirms it. Nothing is stored before """
import flask
from flask_babel import gettext, ngettext
from sqlalchemy.exc import IntegrityError

from db import db
from degrees.degree import StudyPlan
from degrees.degree_change import find_for_change
from degrees.plan_import import PlanImport, read_courses
from table_file import TableFileError, is_confirmed, sent_text
from units.unit_controller import UnitController

class PlanImportController:
    """ Imports the courses of a study plan """

    @staticmethod
    def import_courses(plan_id: int):
        """ Show the courses of the file of the form, or store them in the plan of the given id if
        the user confirmed it (confirm=1), with the text of the file that the page showed. Only in a
        plan without courses, so the import never changes nor repeats the ones that it has """
        plan, access = find_for_change(StudyPlan, plan_id)
        page_url = flask.url_for('edit_unit', unit_id=plan.unit.id, plan=plan.id,
            _anchor='curriculum')
        try:
            if plan.courses:
                raise TableFileError(gettext('The plan already has courses, so nothing was'
                    ' imported.'))
            text = sent_text('courses')[0]
            courses = PlanImport(plan, access, read_courses(text))
            # The courses and units may have changed since the page showed them
            if not is_confirmed() or courses.errors:
                return PlanImportController.render(courses, text, page_url)
            courses.store()
        except TableFileError as error:
            flask.flash(str(error), 'error')
            return flask.redirect(page_url)
        except IntegrityError:
            # Codes or names that the database reads as equal, but not Python
            db.session.rollback()
            flask.flash(gettext('Two courses or emphases of the file have the same name, so nothing'
                ' was imported.'), 'error')
            return flask.redirect(page_url)
        count = len(courses.courses_read)
        flask.flash(ngettext('%(num)d course imported.', '%(num)d courses imported.', count),
            'success')
        return flask.redirect(page_url)

    @staticmethod
    def render(courses: PlanImport, text: str, page_url: str):
        """ Show the courses of the file and the button that imports them, or its errors """
        plan = courses.plan
        return flask.render_template('plan_import.html', it={
            'title': gettext('Import the courses of plan %(plan)s of %(degree)s', plan=plan.code,
                degree=plan.degree.full_name()),
            'user': flask.session.get('user'),
            'plan': plan,
            'courses': courses,
            'text': text,
            'breadcrumbs': [UnitController.institutions_link(),
                UnitController.institution_link(plan.unit.institution()),
                { 'href': page_url, 'text': plan.unit.short_name() }],
            'back_url': page_url,
        })
