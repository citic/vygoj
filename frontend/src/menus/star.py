""" The stars that the users give to courses and academic units (#250), which keep them at the start
of the menus of the header (menus/course_menu.py, menus/unit_menu.py). They are private: only their
user sees them. See "Menus of courses and units" in design/readme.adoc """
from db import commit_unique, db

# Most stars of a user in the courses, and in the units, so the menu shows all of them
MAX_STARS = 10

class Star(db.Model):
    """ A star of a user, in a course or in a unit """
    __tablename__ = 'stars'
    __table_args__ = (
        db.UniqueConstraint('user_id', 'course_name'),
        db.UniqueConstraint('user_id', 'unit_id'),
        db.CheckConstraint('(course_name IS NULL) <> (unit_id IS NULL)', name='stars_item_check'),
    )
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'),
        nullable=False)
    # The name of the course, the same one in every repo and section that has it. The star stays
    # when the user may not enter the course anymore, and the menu leaves it out
    course_name = db.Column(db.String(64))
    unit_id = db.Column(db.Integer, db.ForeignKey('academic_units.id', ondelete='CASCADE'),
        index=True)

    @staticmethod
    def course_names(user_id: int) -> set:
        """ Return the names of the courses with a star of the user """
        return set(db.session.scalars(db.select(Star.course_name)
            .where(Star.user_id == user_id, Star.course_name.is_not(None))))

    @staticmethod
    def unit_ids(user_id: int) -> set:
        """ Return the ids of the units with a star of the user """
        return set(db.session.scalars(db.select(Star.unit_id)
            .where(Star.user_id == user_id, Star.unit_id.is_not(None))))

    @staticmethod
    def add(user_id: int, **item):
        """ Give a star of the user to the course (course_name) or unit (unit_id), and commit it. A
        star that another request gave meanwhile, e.g. a double click, stays, and a unit that was
        deleted meanwhile gets none """
        db.session.add(Star(user_id=user_id, **item))
        commit_unique()

    @staticmethod
    def remove(user_id: int, **item):
        """ Take the star of the user from the course (course_name) or unit (unit_id), if it has
        one, and commit it """
        db.session.execute(db.delete(Star).filter_by(user_id=user_id, **item))
        db.session.commit()
