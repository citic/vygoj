""" The students of the study plans of the degrees (#256): the ones that an academic unit admitted
to each one. A student is in one plan of a degree, and may be in several degrees. See "Students of
the degrees" in design/readme.adoc """
from sqlalchemy.orm import contains_eager

from data_table import fold
from db import db, is_id
from degrees.degree import Degree, StudyPlan
from students.institution_student import InstitutionStudent
from units.academic_unit import AcademicUnit

# Most students of a study plan. The page of the unit has all of them
MAX_PLAN_STUDENTS = 2000

class PlanStudent(db.Model):
    """ A student of a study plan """
    __tablename__ = 'plan_students'
    __table_args__ = (db.UniqueConstraint('student_id', 'degree_id'),)
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey('institution_students.id',
        ondelete='CASCADE'), nullable=False)
    # A plan with students is not deleted, nor its degree
    plan_id = db.Column(db.Integer, db.ForeignKey('study_plans.id'), nullable=False, index=True)
    # The degree of the plan, where a student has only one. A plan never moves to another degree
    degree_id = db.Column(db.Integer, db.ForeignKey('degrees.id'), nullable=False)
    student = db.relationship(InstitutionStudent)
    plan = db.relationship(StudyPlan)

    @staticmethod
    def find(plan_student_id: int) -> 'PlanStudent | None':
        """ Return the student of a plan of the given id, or None """
        return db.session.get(PlanStudent, plan_student_id) if is_id(plan_student_id) else None

    @property
    def unit(self) -> AcademicUnit:
        """ The unit that offers the degree, whose managers change its students """
        return self.plan.unit

    def ids(self) -> dict:
        """ Return the ids of the student and their plan for the activity log, which never has
        their code, name, nor email """
        return { 'plan_student_id': self.id, 'plan_id': self.plan_id,
            'institution_student_id': self.student_id }

def students_of(plan: StudyPlan) -> list:
    """ Return the students of the plan (PlanStudent), by their names """
    students = db.session.scalars(db.select(PlanStudent).join(PlanStudent.student)
        .options(contains_eager(PlanStudent.student)).where(PlanStudent.plan_id == plan.id))
    return sorted(students, key=lambda row: (fold(row.student.fullname), row.student.student_code))

def plans_of(user_id: int) -> list:
    """ Return the study plans where the user is a student, in the order in which they were admitted
    to them, but the ones in preparation, which only their units see """
    plans = db.session.scalars(db.select(StudyPlan).join(PlanStudent,
        PlanStudent.plan_id == StudyPlan.id).join(PlanStudent.student)
        .where(InstitutionStudent.user_id == user_id).order_by(PlanStudent.id))
    return [plan for plan in plans if plan.start_date() is not None]

def student_counts(unit: AcademicUnit) -> dict:
    """ Return how many students each study plan of the unit has, as {plan id: count}, without the
    plans that have none """
    return dict(map(tuple, db.session.execute(db.select(PlanStudent.plan_id, db.func.count())
        .join(Degree, Degree.id == PlanStudent.degree_id).where(Degree.unit_id == unit.id)
        .group_by(PlanStudent.plan_id))))

def delete_unused_students(institution_id: int) -> None:
    """ Delete the students of the institution who are in no study plan, in the transaction of the
    request """
    db.session.flush()
    db.session.execute(db.delete(InstitutionStudent).where(
        InstitutionStudent.institution_id == institution_id,
        ~db.exists().where(PlanStudent.student_id == InstitutionStudent.id)))
