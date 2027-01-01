""" The form of who coordinates a course in the term of an offer (offers/teaching_team.py), which
the page of the unit shows over the courses of the offer (static/js/floating-form.js) """
import flask_wtf
import wtforms
from flask_babel import gettext, lazy_gettext
from wtforms import validators, widgets

from db import is_id
from offers.professor_search import active_professors

class CoordinatorForm(flask_wtf.FlaskForm):
    """ The professor who coordinates the course. Its ids are not the ones of the other forms of the
    page """
    # The text that finds the professor (static/js/admin/course-coordinator.js), and the id of the
    # chosen one
    coordinator = wtforms.StringField(lazy_gettext('Coordinator'), id='course_coordinator')
    coordinator_id = wtforms.IntegerField(id='course_coordinator_id', widget=widgets.HiddenInput(),
        validators=[validators.Optional()])
    # Not only "remove", which would hide the method of the form with that name from its script
    remove_coordinator = wtforms.BooleanField(lazy_gettext('Remove the coordination'))
    # Only if the institution lets coordinators see grades. A new coordinator does not take the
    # permission of the previous one: the script clears the box
    sees_grades = wtforms.BooleanField(lazy_gettext('Sees the grades of the sections that others'
        ' teach'))

    def chosen_id(self) -> int | None:
        """ Return the id of the user who will coordinate the course, or None if nobody will """
        return None if self.remove_coordinator.data else self.coordinator_id.data

    def check(self, current_id: int | None):
        """ Add an error to the form if who it chooses is not a professor. The current coordinator,
        of the given id, may stay """
        user_id = self.chosen_id()
        if self.remove_coordinator.data or (user_id is not None and user_id == current_id):
            return
        if not is_id(user_id) or not active_professors({ user_id }):
            self.coordinator.errors = [gettext('Choose a professor in the list.')]

def coordinator_values(team) -> dict:
    """ Return the fields of the form of a course with the given TeachingTeam, or None, for its
    script """
    user = team and team.coordinator
    return { 'coordinator': user and (user.fullname or user.username),
        'coordinator_id': user and user.id,
        # The value of the box, in a list as the ones of a group of them (floating-form.js)
        'sees_grades': ['y'] if user and team.sees_grades else [] }
