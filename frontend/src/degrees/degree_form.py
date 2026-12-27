""" The forms of a degree and of a study plan (degrees/degree.py), which the page of an academic
unit shows over its table of degrees (static/js/floating-form.js) """
import flask_wtf
import wtforms
from flask_babel import gettext, lazy_gettext
from wtforms import validators

from courses.course_section import TERMS
from db import db
from degrees.degree import (DEGREE_LEVELS, MAX_CODE_LENGTH, MAX_START_YEAR, MAX_TITLE_LENGTH,
    MIN_START_YEAR, Degree, StudyPlan)
from forms import choices, clean_line

class CodeForm(flask_wtf.FlaskForm):
    """ The code of a degree or of a plan, unique in its place. Sizes are the ones of the
    columns """
    code = wtforms.StringField(lazy_gettext('Code'), filters=[clean_line],
        validators=[validators.DataRequired(), validators.Length(max=MAX_CODE_LENGTH)])

    def has_same_code(self, item: Degree | StudyPlan, place) -> bool:
        """ Return whether another row of the table of the item has the code, among the ones of the
        given SQL condition, without regard to case """
        model = type(item)
        same_code = db.select(model.id).where(place,
            db.func.lower(model.code) == db.func.lower(self.code.data))
        if item.id is not None:
            same_code = same_code.where(model.id != item.id)
        return db.session.scalar(same_code.limit(1)) is not None

class DegreeForm(CodeForm):
    """ The data of a degree """
    level = wtforms.SelectField(lazy_gettext('Degree level'),
        choices=choices(DEGREE_LEVELS.items()))
    title = wtforms.StringField(lazy_gettext('Title'), filters=[clean_line],
        validators=[validators.DataRequired(), validators.Length(max=MAX_TITLE_LENGTH)])

    def check(self, degree: Degree):
        """ Add an error to the form if another degree of the institution has the code """
        if self.has_same_code(degree, Degree.institution_id == degree.institution_id):
            self.code.errors.append(gettext('Another degree of the institution has this code.'))

class PlanForm(CodeForm):
    """ The data of a study plan """
    title = wtforms.StringField(lazy_gettext('Title'), filters=[clean_line],
        validators=[validators.Length(max=MAX_TITLE_LENGTH)])
    start_year = wtforms.IntegerField(lazy_gettext('In force since'),
        validators=[validators.Optional(), validators.NumberRange(MIN_START_YEAR, MAX_START_YEAR)])
    start_term = wtforms.SelectField(lazy_gettext('Term'), default='',
        choices=choices([('', lazy_gettext('No term')), *((term, term) for term in TERMS)]))

    def check(self, plan: StudyPlan):
        """ Add an error to the form if another plan of the degree has the code, or if it has a
        term without its year """
        if self.has_same_code(plan, StudyPlan.degree_id == plan.degree_id):
            self.code.errors.append(gettext('Another plan of the degree has this code.'))
        if self.start_term.data and self.start_year.data is None:
            self.start_year.errors.append(gettext('Write the year of the term.'))
