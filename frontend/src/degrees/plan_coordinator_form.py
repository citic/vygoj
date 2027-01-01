""" The form of who coordinates an emphasis of a study plan, or its common courses
(degrees/plan_coordinator.py), which the page of the unit shows over the curriculum
(static/js/admin/curriculum.js) """
import wtforms
from flask_babel import lazy_gettext
from wtforms import validators, widgets

from offers.coordinator_form import CoordinatorForm

class PlanCoordinatorForm(CoordinatorForm):
    """ The professor who coordinates it, found as the one of a course of an offer. Its ids are not
    the ones of the other forms of the page """
    coordinator = wtforms.StringField(lazy_gettext('Coordinator'), id='plan_coordinator')
    coordinator_id = wtforms.IntegerField(id='plan_coordinator_id', widget=widgets.HiddenInput(),
        validators=[validators.Optional()])
    remove_coordinator = wtforms.BooleanField(lazy_gettext('Remove the coordination'),
        id='remove_plan_coordinator')
    # They coordinate no sections
    sees_grades = None
