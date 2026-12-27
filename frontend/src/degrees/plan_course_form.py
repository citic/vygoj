""" The form of a course of a study plan (degrees/plan_course.py), which floats over its box in the
curriculum of the plan (static/js/admin/curriculum.js) """
import flask_wtf
import wtforms
from flask_babel import gettext, lazy_gettext
from wtforms import validators, widgets

from degrees.degree import MAX_CODE_LENGTH, StudyPlan
from degrees.plan_course import (MAX_COURSE_NAME_LENGTH, MAX_CREDITS, InstitutionCourse,
    PlanCourse, is_slot, term_name)
from forms import choices, clean_line
from units.academic_unit import AcademicUnit
from units.unit_access import UnitAccess

class PlanCourseForm(flask_wtf.FlaskForm):
    """ The data of a course in a plan. Its ids are not the ones of the forms of the degrees nor of
    the unit, which are in the same page """
    code = wtforms.StringField(lazy_gettext('Course code'), id='course_code', filters=[clean_line],
        validators=[validators.DataRequired(), validators.Length(max=MAX_CODE_LENGTH)])
    credits = wtforms.IntegerField(lazy_gettext('Credits'), id='course_credits',
        validators=[validators.InputRequired(), validators.NumberRange(0, MAX_CREDITS)])
    term = wtforms.SelectField(lazy_gettext('Term'), id='course_term', coerce=int)
    name = wtforms.StringField(lazy_gettext('Name'), id='course_name', filters=[clean_line],
        validators=[validators.Length(max=MAX_COURSE_NAME_LENGTH)])
    # The text that finds the unit (static/js/admin/teaching-unit.js), and the id of the chosen one
    unit = wtforms.StringField(lazy_gettext('Academic unit that teaches it'), id='course_unit')
    unit_id = wtforms.IntegerField(id='course_unit_id', widget=widgets.HiddenInput(),
        validators=[validators.Optional()])

    def __init__(self, terms: int, **kwargs):
        """ Make the form of a course in one of the first terms of the plan """
        super().__init__(**kwargs)
        self.term.choices = choices((number, term_name(number)) for number in range(1, terms + 1))

    def renames(self, item: PlanCourse, course: InstitutionCourse) -> bool:
        """ Return whether the name and unit of the form are for the course, which has its code. A
        code without name is not: whoever wrote it did not see the unit of the course, so the plan
        takes the course as it is """
        return bool(self.name.data) or item.course is course

    def check(self, plan: StudyPlan, item: PlanCourse, access: UnitAccess):
        """ Add an error to the form if the plan has the course already, if it has no name nor a
        unit of the institution, or if any of both is not the one that the course has in the plans
        of other units, which the user does not manage """
        code, name = self.code.data, self.name.data
        unit = AcademicUnit.find(self.unit_id.data)
        if unit is None or unit.institution().id != plan.degree.institution_id:
            self.unit.errors.append(gettext('Choose an academic unit in the list.'))
            unit = None
        course = None if is_slot(code) else InstitutionCourse.with_code(
            plan.degree.institution_id, code)
        if course is None:
            if not name:
                self.name.errors.append(gettext('Write the name of the course.'))
        elif any(other.course_id == course.id and other.id != item.id for other in plan.courses):
            self.code.errors.append(gettext('The plan already has this course.'))
        elif self.renames(item, course) and not course.may_change(access):
            if name and name != course.name:
                self.name.errors.append(gettext('This course is also in study plans that you do'
                    ' not manage, with the name: %(name)s', name=course.name))
            if unit and unit.id != course.unit_id:
                self.unit.errors.append(gettext('This course is also in study plans that you do'
                    ' not manage, taught by: %(unit)s', unit=course.unit.full_name()))
