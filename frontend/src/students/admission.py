""" Who may enroll by themselves in the open sections (#260). VygOJ takes the place of the
enrollment system of the institution in the sections that the academic units offer, so the study
plans tell it: a student takes the courses of their plans (students/plan_student.py), the
complementary courses of their institution, and the free courses, which everybody may take. Nobody
finds the other courses, but a section that is reserved for other careers is shown, with the reason
why they cannot enroll. The requisites never stop them: VygOJ may not know that they passed a
course. The sections that the
professors offer by themselves, and the students whom they add to any section, do not follow these
rules. See "Enrollment by study plan" in design/readme.adoc """
from flask_babel import gettext

from courses.course_section import CourseSection, Enrollment
from courses.section_audience import COMPLEMENTARY, FREE, REGULAR
from db import db
from degrees.plan_course import PlanCourse
from students.institution_student import InstitutionStudent
from students.plan_student import plans_of

# Why a user may not enroll in a section: its course is not in a study plan of theirs, they are not
# a student of its institution, or it is reserved for other careers
NOT_IN_PLAN, NOT_STUDENT, RESERVED = 'not_in_plan', 'not_student', 'reserved'

class Admission:
    """ What the study plans of a user let them take """

    def __init__(self, user_id: int):
        self.user_id = user_id
        plans = plans_of(user_id)
        # The ids of the careers where they are a student, of the courses of their study plans
        # (InstitutionCourse), in any emphasis, and of the institutions where they study
        self.degree_ids = { plan.degree_id for plan in plans }
        self.course_ids = set(db.session.scalars(db.select(PlanCourse.course_id).where(
            PlanCourse.plan_id.in_([plan.id for plan in plans]),
            PlanCourse.course_id.is_not(None)))) if plans else set()
        self.institution_ids = set(db.session.scalars(db.select(InstitutionStudent.institution_id)
            .where(InstitutionStudent.user_id == user_id)))

    def condition(self):
        """ Return the SQL condition of the sections that the user finds, if they are open: the ones
        where they may enroll, as obstacle() tells, and the ones of their plans that are reserved
        for others """
        return db.or_(CourseSection.offer_id.is_(None), CourseSection.kind == FREE,
            db.and_(CourseSection.kind == COMPLEMENTARY,
                CourseSection.institution_id.in_(self.institution_ids)),
            db.and_(CourseSection.kind == REGULAR,
                CourseSection.offered_course_id.in_(self.course_ids)))

    def obstacle(self, section: CourseSection) -> str | None:
        """ Return why the user may not enroll in the section (NOT_IN_PLAN, NOT_STUDENT, or
        RESERVED), or None if they may """
        if section.kind == COMPLEMENTARY and section.institution_id not in self.institution_ids:
            return NOT_STUDENT
        if section.enrolls_by_plan:
            if section.offered_course_id not in self.course_ids:
                return NOT_IN_PLAN
            reserved_ids = { degree.id for degree in section.reserved_degrees }
            if reserved_ids and reserved_ids.isdisjoint(self.degree_ids):
                return RESERVED
        return None

    @staticmethod
    def explain(obstacle: str, section: CourseSection) -> str:
        """ Return the obstacle of the section for the user """
        if obstacle == RESERVED:
            return gettext('Section %(number)s of %(name)s is reserved for %(degrees)s.',
                number=section.padded_number(), name=section.course_name,
                degrees=section.reserved_names())
        if obstacle == NOT_STUDENT:
            return gettext('%(name)s is a complementary course, only for the students of its'
                ' institution. If you are one, ask your academic unit to add you to the students of'
                ' your degree.', name=section.course_name)
        return gettext('%(name)s is not in your study plan, so you cannot enroll in it. If it'
            ' should be, ask your academic unit.', name=section.course_name)

    def hidden_count(self) -> int:
        """ Return how many courses have open sections that the user does not find, because their
        study plans do not have them: the ones of the institutions where they study, or of every
        one if they are a student of none, which may be a mistake of their academic unit """
        taken = db.select(CourseSection.offered_course_id).join(Enrollment,
            Enrollment.section_id == CourseSection.id).where(Enrollment.user_id == self.user_id,
            Enrollment.is_active(), CourseSection.offered_course_id.is_not(None))
        query = db.select(db.func.count(CourseSection.offered_course_id.distinct())).where(
            CourseSection.open_condition(), CourseSection.offer_id.is_not(None),
            CourseSection.kind == REGULAR,
            CourseSection.offered_course_id.not_in(self.course_ids),
            CourseSection.offered_course_id.not_in(taken))
        if self.institution_ids:
            query = query.where(CourseSection.institution_id.in_(self.institution_ids))
        return db.session.scalar(query)
