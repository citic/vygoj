""" What coordinates a part of a study plan: an emphasis (degrees/plan_emphasis.py), or the courses
that all of them share (degrees/degree.py). It only tells students and professors whom to ask: it
gives no permissions. See "Emphases and electives" in design/readme.adoc """
from sqlalchemy.orm import declared_attr

from db import db
from users import User

class Coordinated:
    """ The part of a plan or emphasis about who coordinates it """
    @declared_attr
    def coordinator_id(self):
        """ The id of the user who coordinates it, or None if nobody does, also after their account
        is deleted """
        return db.Column(db.Integer, db.ForeignKey('users.id', ondelete='SET NULL'), index=True)

    @declared_attr
    def coordinator(self):
        """ The User of coordinator_id """
        # Pylint takes the column for the method that declares it
        return db.relationship(User, foreign_keys=[self.coordinator_id])
