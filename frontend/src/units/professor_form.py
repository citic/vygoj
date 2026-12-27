""" The form of a professor of an academic unit (units/unit_professor.py), which the page of the
unit shows over its tables of professors (static/js/floating-form.js) """
import flask_wtf
import wtforms
from flask_babel import gettext, lazy_gettext
from wtforms import validators

from db import db
from forms import choices, clean_line
from units.academic_unit import AcademicUnit
from units.head_search import find_head
from units.unit_access import UnitAccess
from units.unit_professor import (APPOINTMENTS, MAX_WEEKLY_HOURS, PROFESSOR_STATUSES,
    UnitProfessor)
from users import MAX_USERNAME_LENGTH, User

class ProfessorForm(flask_wtf.FlaskForm):
    """ The data of a professor of a unit. Its ids are not the ones of the other forms of the
    page """
    # The username or email of a registered user, only for a new professor
    user = wtforms.StringField(lazy_gettext('Professor'), id='professor_user',
        filters=[clean_line], validators=[validators.Length(max=MAX_USERNAME_LENGTH)])
    appointment = wtforms.SelectField(lazy_gettext('Appointment'), id='professor_appointment',
        choices=choices(APPOINTMENTS.items()))
    weekly_hours = wtforms.IntegerField(lazy_gettext('Hours per week'), id='professor_hours',
        validators=[validators.InputRequired(), validators.NumberRange(0, MAX_WEEKLY_HOURS)])
    status = wtforms.SelectField(lazy_gettext('Status'), id='professor_status',
        choices=choices(PROFESSOR_STATUSES.items()))
    is_base = wtforms.BooleanField(lazy_gettext('It is their base unit'), id='professor_is_base')
    # The id of the base unit that the user agreed to replace with this one, not shown
    replaced_base_id = wtforms.IntegerField(validators=[validators.Optional()])

    def read_user(self, unit: AcademicUnit, access: UnitAccess) -> User | None:
        """ Return the active user of the username or email of the form, whom the logged user may
        find as the head of a unit, or None, with an error in the field, if there is none or if they
        are in the unit already """
        user = find_head(self.user.data, access) if self.user.data else None
        if user is None:
            self.user.errors.append(gettext('No registered user has this username nor email. A'
                ' person without an account must log in to VygOJ first.'))
        elif db.session.scalar(db.select(UnitProfessor.id)
                .filter_by(unit_id=unit.id, user_id=user.id)):
            self.user.errors.append(gettext('%(name)s is already among the professors of the unit,'
                ' maybe the former ones.', name=user.fullname or user.username))
            return None
        return user
