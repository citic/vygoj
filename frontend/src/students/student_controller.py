""" The requests that correct and remove the students of a study plan (students/plan_student.py),
for administrators and who heads the unit, or a unit that contains it, and what the Students tab of
the page of the unit shows (units/unit_page.py). A file adds them
(students/student_import_controller.py). Their data are personal: nobody else sees them, and the
activity log never has them. Their grades are only for who heads the unit itself
(UnitAccess.sees_grades()). See "Students of the degrees" in design/readme.adoc """
import flask
from flask_babel import gettext

from activity_log import log_event
from db import commit_unique, db
from degrees.degree import PLAN_STATES, StudyPlan, degrees_of
from students.institution_student import link_accounts
from students.plan_progress import plan_progress
from students.plan_student import (PlanStudent, delete_unused_students, student_counts,
    students_of)
from students.student_form import StudentForm
from units.academic_unit import AcademicUnit
from units.unit_access import UnitAccess
from units.unit_change import changed_values, find_for_change, refuse, refuse_form
from units.unit_viewer import UnitViewer

def student_tab(viewer: UnitViewer) -> dict | None:
    """ Return what the Students tab of the page of a unit shows (student_macros.html), or None for
    who does not manage the unit, for whom the tab does not exist: the study plan that the URL
    chooses (?students=<id>), or else the one of default_plan(). Stop the request with 404 if the
    unit has no such plan """
    if not viewer.can_edit:
        return None
    plans = plans_with_students(viewer.unit)
    plan = default_plan(plans)
    if 'students' in flask.request.args:
        plan_id = flask.request.args.get('students', type=int)
        plan = next((plan for plan, _, _ in plans if plan.id == plan_id), None)
        if plan is None:
            flask.abort(404)
    return tab_view(viewer.unit, plans, plan)

def tab_view(unit: AcademicUnit, plans: list, plan: StudyPlan | None) -> dict:
    """ Return the plans of the tab (plans_with_students()), and the students of the chosen one
    (PlanStudent), with their grades in its courses (plan_progress()) only for who sees them, or
    None for the others and if it has no students """
    students = students_of(plan) if plan else []
    shows_grades = UnitAccess.sees_grades(unit)
    return { 'unit': unit, 'plans': plans, 'plan': plan, 'plan_states': PLAN_STATES,
        'students': students,
        'progress': plan_progress(plan, students) if students and shows_grades else None,
        'form': StudentForm(formdata=None) }

def plans_with_students(unit: AcademicUnit) -> list:
    """ Return the study plans of the degrees of the unit that students complete, not the ones
    of its service, complementary, and free courses, as [(plan, state, number of students)], without
    the ones in preparation that have no students """
    counts = student_counts(unit)
    return [(plan, state, counts.get(plan.id, 0)) for degree in degrees_of(unit)
        if degree.is_career for plan, state in degree.plan_rows()
        if state != 'preparation' or plan.id in counts]

def default_plan(plans: list) -> StudyPlan | None:
    """ Return the plan that the tab shows at first among the given ones (plans_with_students()):
    the last one that started of the ones in force, or else the first one, if any """
    current = [plan for plan, state, _ in plans if state == 'current']
    if current:
        return max(current, key=lambda plan: (plan.start_date(), plan.id))
    return plans[0][0] if plans else None

class StudentController:
    """ Corrects and removes the students of the study plans. Each change answers their table
    again """

    @staticmethod
    def edit_student(plan_student_id: int):
        """ Correct the data of the student of the given id in a study plan, which are the same ones
        in all their degrees of the institution """
        place, _ = find_for_change(PlanStudent, plan_student_id)
        student, form = place.student, StudentForm()
        if form.validate_on_submit():
            form.check(student)
        if form.errors:
            return refuse_form(form)
        old_values = student.values()
        form.populate_obj(student)
        changes = changed_values(old_values, student.values())
        if 'email' in changes:
            link_accounts(student.institution_id, [student])
        if not commit_unique():
            return refuse({ 'student_code': gettext('The change could not be saved, because'
                ' something changed meanwhile. Reload the page and try again.') })
        if changes:
            # What changed, but not its values, which are personal data
            log_event('plan_student', { 'action': 'update', **place.ids(),
                'changes': sorted(changes) })
        return StudentController.answer(place.plan)

    @staticmethod
    def delete_student(plan_student_id: int):
        """ Remove the student of the given id from their study plan, e.g. one who left the degree.
        Their account, enrollments, and grades stay, and so do their other degrees """
        place, _ = find_for_change(PlanStudent, plan_student_id)
        plan, ids = place.plan, place.ids()
        db.session.delete(place)
        delete_unused_students(plan.degree.institution_id)
        db.session.commit()
        log_event('plan_student', { 'action': 'delete', **ids })
        return StudentController.answer(plan)

    @staticmethod
    def answer(plan: StudyPlan):
        """ Answer the plans and the students of the given one, after a change """
        return flask.render_template('plan_students.html',
            it=tab_view(plan.unit, plans_with_students(plan.unit), plan))
