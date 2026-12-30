""" How much each user visits the pages of the academic units lately (#250), for the most visited
ones of the menu of units (menus/unit_menu.py), which only that user sees. The visits to courses
are counted by day in daily_activity.py, for the charts of the users. The ones to units need no
history, so each user has a row per unit, whose weight loses value with time as visit_weight()
tells. See "Menus of courses and units" in design/readme.adoc """
import flask
from flask import current_app as app
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import SQLAlchemyError

from activity_log import is_page_visit
from courses.section_calendar import today
from daily_activity import visit_weight
from db import db, execute_apart, is_id
from units.academic_unit import AcademicUnit
from users import User

class UnitVisit(db.Model):
    """ The visits of a user to the pages of a unit """
    __tablename__ = 'unit_visits'
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'),
        primary_key=True)
    unit_id = db.Column(db.Integer, db.ForeignKey('academic_units.id', ondelete='CASCADE'),
        primary_key=True, index=True)
    # The sum of what each visit weighed in the last day when the user visited the unit
    weight = db.Column(db.Float, nullable=False)
    last_day = db.Column(db.Date, nullable=False)

    @staticmethod
    def current_weight():
        """ Return the SQL expression of what the visits of a row weigh today """
        return UnitVisit.weight * visit_weight(UnitVisit.last_day)

    @staticmethod
    def count(unit_id: int):
        """ Count a visit of the logged user, if any, to the unit of the given id. It does nothing
        for a script of a page, nor if the unit or the user do not exist. It has its own
        transaction, and a failure is logged, but it never stops the request """
        user = flask.session.get('user')
        if not user or not is_id(unit_id) or not is_page_visit():
            return
        statement = postgresql.insert(UnitVisit).from_select(
            ['user_id', 'unit_id', 'weight', 'last_day'],
            db.select(User.id, AcademicUnit.id, db.literal(1.0), db.literal(today()))
                .join_from(User, AcademicUnit, db.true())
                .where(User.username == user.get('email'), AcademicUnit.id == unit_id))
        try:
            execute_apart(statement.on_conflict_do_update(
                constraint=UnitVisit.__table__.primary_key,
                set_={ 'weight': UnitVisit.current_weight() + 1, 'last_day': today() }))
        except SQLAlchemyError:
            app.logger.exception('could not count a visit to the unit %s', unit_id)
