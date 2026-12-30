""" The form of a course of a study plan (degrees/plan_course.py), which floats over its box in the
curriculum of the plan (static/js/admin/curriculum.js) """
import flask_wtf
import wtforms
from flask_babel import gettext, lazy_gettext
from wtforms import validators, widgets

from degrees.degree import MAX_CODE_LENGTH, StudyPlan
from degrees.plan_course import (ELECTIVES, MAX_COURSE_NAME_LENGTH, MAX_CREDITS,
    InstitutionCourse, PlanCourse, is_slot, term_name)
from degrees.requisites import (MAX_REQUISITES_LENGTH, RequisiteError, all_codes, change_codes,
    is_requisite_code, parse_requisites, rename_requisite, write_requisites)
from degrees.service_courses import may_have, service_units
from forms import choices, clean_line
from units.academic_unit import AcademicUnit
from units.unit_access import UnitAccess

# Longest text of the fields of the requisites, whose words take more than the signs of the database
MAX_REQUISITES_TEXT = 2 * MAX_REQUISITES_LENGTH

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
    requisites = wtforms.StringField(lazy_gettext('Requisites'), id='course_requisites',
        filters=[clean_line], validators=[validators.Length(max=MAX_REQUISITES_TEXT)])
    corequisites = wtforms.StringField(lazy_gettext('Corequisites'), id='course_corequisites',
        filters=[clean_line], validators=[validators.Length(max=MAX_REQUISITES_TEXT)])

    # The emphases that have the course, or none if it is common to all of them
    emphases = wtforms.SelectMultipleField(lazy_gettext('Emphases'), id='course_emphases',
        coerce=int, option_widget=widgets.CheckboxInput())

    def __init__(self, plan: StudyPlan, terms: int, **kwargs):
        """ Make the form of a course in one of the first terms of the plan, or an elective """
        super().__init__(**kwargs)
        self.term.choices = choices((number, term_name(number, plan))
            for number in [*range(1, terms + 1), ELECTIVES])
        if not plan.is_career:
            self.term.label.text = gettext('Level')
        self.emphases.choices = choices((emphasis.id, emphasis.name)
            for emphasis in plan.emphases)

    def renames(self, item: PlanCourse, course: InstitutionCourse) -> bool:
        """ Return whether the name and unit of the form are for the course, which has its code. A
        code without name is not: whoever wrote it did not see the unit of the course, so the plan
        takes the course as it is """
        return bool(self.name.data) or item.course is course

    def check(self, plan: StudyPlan, item: PlanCourse, access: UnitAccess,
            codes: dict | None = None):
        """ Add an error to the form if the plan has the course already, if it has no name nor a
        unit of the institution, if any of both is not the one of a course that the user may not
        change, or if the plan may not have it because of the unit that teaches it. Check its
        requisites too. codes are the ones of the courses that the plan will have, by themselves in
        lower case, or else the ones that it has """
        if codes is None:
            codes = { other.code.lower(): other.code for other in plan.courses }
        for field in (self.requisites, self.corequisites):
            self.check_requisites(field, codes)
        self.check_code(plan, item)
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
        elif error := repeated_error([other for other in plan.courses
                if other.course_id == course.id and other.id != item.id],
                [emphasis for emphasis in plan.emphases if emphasis.id in self.emphases.data]):
            self.code.errors.append(error)
        elif self.renames(item, course):
            self.check_change(course, unit, access)
        # A code alone takes the course as it is, with its unit
        teacher = unit if course is None or self.renames(item, course) else course.unit
        if teacher and not self.unit.errors and not self.code.errors:
            self.check_teacher(plan, item, course, teacher)

    def check_change(self, course: InstitutionCourse, unit: AcademicUnit | None,
            access: UnitAccess):
        """ Add an error to the name or unit if they are not the ones of the course, and the user
        does not manage the unit that teaches it, nor the one that would teach it """
        name, changes_unit = self.name.data, unit is not None and unit.id != course.unit_id
        if course.may_change(access):
            if changes_unit and not access.may_add(unit):
                self.unit.errors.append(gettext('You do not manage this unit, so you cannot give it'
                    ' a course of %(unit)s.', unit=course.unit.full_name()))
            return
        if name and name != course.name:
            self.name.errors.append(gettext('Only %(unit)s, which teaches this course, changes its'
                ' name: %(name)s', unit=course.unit.full_name(), name=course.name))
        if changes_unit:
            self.unit.errors.append(gettext('This course is taught by %(unit)s, which is the only'
                ' one that can change it.', unit=course.unit.full_name()))

    def check_teacher(self, plan: StudyPlan, item: PlanCourse, course: InstitutionCourse | None,
            teacher: AcademicUnit):
        """ Add an error if the plan takes a course that another unit, the teacher, teaches, unless
        it is one of the service courses of that unit, which the plan of the ones of a unit never
        takes. The courses that the plan already has are not checked again, and a slot is not a
        course """
        if plan.is_service:
            if plan.unit not in teacher.path():
                self.unit.errors.append(gettext('The service courses of %(unit)s are the ones that'
                    ' it teaches.', unit=plan.unit.full_name()))
            return
        is_same = course is not None and item.course is course and teacher.id == course.unit_id
        if is_slot(self.code.data) or is_same:
            return
        offering_units = service_units([course])[course.id] if course else set()
        if not may_have(plan.unit, teacher, offering_units):
            self.code.errors.append(gettext('%(code)s is not a service course of %(unit)s. A study'
                ' plan takes a course of another unit only if the plan of the service courses of'
                ' that unit has it.', code=self.code.data, unit=teacher.full_name()))

    def check_code(self, plan: StudyPlan, item: PlanCourse):
        """ Add an error to the code if the requisites of the other courses cannot have it, or if it
        is the one of a slot among service or free courses, which nobody has to complete """
        code = self.code.data
        if not plan.is_career and is_slot(code):
            self.code.errors.append(gettext('This plan has only courses, whose codes do not end'
                ' with a hyphen.'))
        if not is_requisite_code(code):
            self.code.errors.append(gettext('A code has no commas, nor "and" or "or" between'
                ' spaces.'))
        elif item.id and any(len(rename_requisite(text, item.code, code)) > MAX_REQUISITES_LENGTH
                for other in plan.courses for text in (other.requisites, other.corequisites)):
            self.code.errors.append(gettext('The requisites of other courses would be too long with'
                ' this code.'))

    def check_requisites(self, field: wtforms.StringField, codes: dict):
        """ Give the field the text of the requisites that the database keeps, with the codes as the
        plan writes them, or add an error if it is not a list of codes, or if it has the one of the
        course itself """
        try:
            requisites = change_codes(parse_requisites(field.data),
                lambda code: codes.get(code.lower(), code))
        except RequisiteError:
            requisites = None
        # Codes with spaces are rare: two of them without a comma are not one
        if requisites is None or any(len(code) > MAX_CODE_LENGTH or (' ' in code
                and code.lower() not in codes) for code in all_codes(requisites)):
            field.errors.append(gettext('Write the codes of the courses with commas, "and", or "or"'
                ' between them, e.g. CI-0110, CI-0111 or CI-0112.'))
            return
        if self.code.data.lower() in map(str.lower, all_codes(requisites)):
            field.errors.append(gettext('A course does not need itself.'))
        field.data = write_requisites(requisites)
        if len(field.data) > MAX_REQUISITES_LENGTH:
            field.errors.append(gettext('Write up to %(count)d characters.',
                count=MAX_REQUISITES_LENGTH))

def repeated_error(others: list, emphases: list) -> str:
    """ Return the error of a course with the given emphases that a plan already has, in others, the
    PlanCourse of the same course, or an empty text. A course is once in each emphasis, and the
    common ones, without emphases, are in all of them """
    for other in others:
        if not other.emphases:
            return gettext('The plan already has this course.')
        shared = [emphasis for emphasis in other.emphases if not emphases or emphasis in emphases]
        if shared:
            return gettext('The plan already has this course in the emphasis: %(name)s',
                name=shared[0].name)
    return ''
