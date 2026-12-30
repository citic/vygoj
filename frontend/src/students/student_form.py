""" The form of a student of a study plan (students/plan_student.py), which the page of the unit
shows over their table (static/js/floating-form.js), and whose rules check each student of a file
too (students/student_import.py) """
import re

import flask_wtf
import wtforms
from flask_babel import gettext, lazy_gettext
from wtforms import validators

from courses.class_list import MAX_CODE_LENGTH
from db import db
from forms import clean_line
from students.institution_student import InstitutionStudent
from users import EMAIL_PATTERN, MAX_FULLNAME_LENGTH, MAX_USERNAME_LENGTH

def check_email(_form, field):
    """ Validator of the email of a student, with the rules of the class lists """
    if not field.data.isprintable() or not re.match(EMAIL_PATTERN, field.data):
        raise validators.ValidationError(gettext('Write a valid email.'))

class StudentForm(flask_wtf.FlaskForm):
    """ The data of a student. Its ids are not the ones of the other forms of the page """
    student_code = wtforms.StringField(lazy_gettext('Student code'), id='plan_student_code',
        filters=[clean_line, str.upper],
        validators=[validators.DataRequired(), validators.Length(max=MAX_CODE_LENGTH)])
    fullname = wtforms.StringField(lazy_gettext('Full name'), id='plan_student_fullname',
        filters=[clean_line],
        validators=[validators.DataRequired(), validators.Length(max=MAX_FULLNAME_LENGTH)])
    email = wtforms.StringField(lazy_gettext('Email'), id='plan_student_email',
        filters=[clean_line, str.lower],
        validators=[validators.DataRequired(), validators.Length(max=MAX_USERNAME_LENGTH),
            check_email])

    def check(self, student: InstitutionStudent):
        """ Add an error to the form if another student of the institution has the code or the
        email """
        for field, message in (
                (self.student_code, gettext('Another student of the institution has this code.')),
                (self.email, gettext('Another student of the institution has this email.'))):
            if db.session.scalar(db.select(InstitutionStudent.id).where(
                    InstitutionStudent.institution_id == student.institution_id,
                    InstitutionStudent.id != student.id,
                    getattr(InstitutionStudent, field.name) == field.data)):
                field.errors.append(message)
