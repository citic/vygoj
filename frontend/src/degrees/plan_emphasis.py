""" The emphases of a study plan, e.g. Software Engineering: ways to end the same degree, which
share most of its courses. A course of the plan is common to all of them, or only of some ones
(PlanCourse.emphases). See "Emphases and electives" in design/readme.adoc """
import flask_wtf
import wtforms
from flask_babel import gettext, lazy_gettext
from wtforms import validators

from db import db, is_id
from degrees.coordinated import Coordinated
from degrees.degree import StudyPlan
from forms import clean_line
from units.academic_unit import AcademicUnit

MAX_EMPHASIS_NAME_LENGTH = 100
# Most emphases of a study plan
MAX_EMPHASES = 10

class PlanEmphasis(Coordinated, db.Model):
    """ An emphasis of a study plan """
    __tablename__ = 'plan_emphases'
    __table_args__ = (
        db.CheckConstraint("name <> ''", name='plan_emphases_name_check'),
    )
    id = db.Column(db.Integer, primary_key=True)
    plan_id = db.Column(db.Integer, db.ForeignKey('study_plans.id', ondelete='CASCADE'),
        nullable=False)
    # Its name, unique in the plan without regard to case
    name = db.Column(db.String(MAX_EMPHASIS_NAME_LENGTH), nullable=False)
    plan = db.relationship(StudyPlan, back_populates='emphases')

    @staticmethod
    def find(emphasis_id: int) -> 'PlanEmphasis | None':
        """ Return the emphasis of the given id, or None """
        return db.session.get(PlanEmphasis, emphasis_id) if is_id(emphasis_id) else None

    @property
    def unit(self) -> AcademicUnit:
        """ The unit that offers the degree of the plan, whose managers change the emphasis """
        return self.plan.unit

    def own_courses(self) -> list:
        """ Return the courses of the plan that are only in this emphasis, which are deleted with
        it: without any emphasis they would be common to all of them """
        return [item for item in self.plan.courses if item.emphases == [self]]

db.Index('plan_emphases_name_key', PlanEmphasis.plan_id, db.func.lower(PlanEmphasis.name),
    unique=True)

# The emphases of the courses that are not common to all the ones of their plan
plan_course_emphases = db.Table('plan_course_emphases',
    db.Column('plan_course_id', db.Integer, db.ForeignKey('plan_courses.id', ondelete='CASCADE'),
        primary_key=True),
    db.Column('emphasis_id', db.Integer, db.ForeignKey('plan_emphases.id', ondelete='CASCADE'),
        primary_key=True, index=True))

class EmphasisForm(flask_wtf.FlaskForm):
    """ The name of an emphasis. Its id is not the one of the other forms of the page """
    name = wtforms.StringField(lazy_gettext('Name of the emphasis'), id='emphasis_name',
        filters=[clean_line], validators=[validators.DataRequired(),
            validators.Length(max=MAX_EMPHASIS_NAME_LENGTH)])

    def check(self, plan: StudyPlan, emphasis: PlanEmphasis):
        """ Add an error to the form if another emphasis of the plan has the name """
        if any(other.name.lower() == self.name.data.lower() for other in plan.emphases
                if other is not emphasis):
            self.name.errors.append(gettext('Another emphasis of the plan has this name.'))
