""" The forms of a degree and of a study plan (degrees/degree.py), which the page of an academic
unit shows over its table of degrees (static/js/floating-form.js) """
import flask_wtf
import wtforms
from flask_babel import gettext, lazy_gettext
from wtforms import validators

from courses.course_section import TERMS
from db import db
from degrees.degree import (DEGREE_LEVELS, MAX_CODE_LENGTH, MAX_START_YEAR, MAX_TITLE_LENGTH,
    MIN_START_YEAR, UNIT_LEVELS, Degree, StudyPlan)
from forms import choices, clean_line

def code_field(field_id: str) -> wtforms.StringField:
    """ Return the field of the code of a degree or plan, whose size is the one of the column """
    return wtforms.StringField(lazy_gettext('Code'), id=field_id, filters=[clean_line],
        validators=[validators.DataRequired(), validators.Length(max=MAX_CODE_LENGTH)])

def is_code_taken(code: str, item: Degree | StudyPlan, place) -> bool:
    """ Return whether another row of the table of the item has the code, among the ones of the
    given SQL condition, without regard to case """
    model = type(item)
    same_code = db.select(model.id).where(place,
        db.func.lower(model.code) == db.func.lower(code))
    if item.id is not None:
        same_code = same_code.where(model.id != item.id)
    return db.session.scalar(same_code.limit(1)) is not None

def title_field(field_id: str) -> wtforms.StringField:
    """ Return the field of the title of a degree """
    return wtforms.StringField(lazy_gettext('Title'), id=field_id, filters=[clean_line],
        validators=[validators.DataRequired(), validators.Length(max=MAX_TITLE_LENGTH)])

class DegreeForm(flask_wtf.FlaskForm):
    """ The data of a degree. Its ids are not the ones of the other forms of the page """
    code = code_field('degree_code')
    level = wtforms.SelectField(lazy_gettext('Degree level'), id='degree_level',
        choices=choices((level, name) for level, name in DEGREE_LEVELS.items()
            if level not in UNIT_LEVELS))
    title = title_field('degree_title')

    def check(self, degree: Degree):
        """ Add an error to the form if another degree of the institution has the code """
        if is_code_taken(self.code.data, degree, Degree.institution_id == degree.institution_id):
            self.code.errors.append(gettext('Another degree of the institution has this code.'))

class UnitDegreeForm(DegreeForm):
    """ The data of the degree of the service, complementary, or free courses of a unit, whose
    level never changes (degrees/unit_degree.py) """
    code = code_field('unit_degree_code')
    level = None
    title = title_field('unit_degree_title')

class PlanForm(flask_wtf.FlaskForm):
    """ The data of a study plan. Its ids are not the ones of the other forms of the page """
    code = code_field('plan_code')
    title = wtforms.StringField(lazy_gettext('Title'), id='plan_title', filters=[clean_line],
        validators=[validators.Length(max=MAX_TITLE_LENGTH)])
    start_year = wtforms.IntegerField(lazy_gettext('In force since'), id='plan_start_year',
        validators=[validators.Optional(), validators.NumberRange(MIN_START_YEAR, MAX_START_YEAR)])
    start_term = wtforms.SelectField(lazy_gettext('Term'), id='plan_start_term', default='',
        choices=choices([('', lazy_gettext('No term')), *((term, term) for term in TERMS)]))

    def check(self, plan: StudyPlan):
        """ Add an error to the form if another plan of the degree has the code, or if it has a
        term without its year """
        if is_code_taken(self.code.data, plan, StudyPlan.degree_id == plan.degree_id):
            self.code.errors.append(gettext('Another plan of the degree has this code.'))
        if self.start_term.data and self.start_year.data is None:
            self.start_year.errors.append(gettext('Write the year of the term.'))
