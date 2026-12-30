""" The grades of the students in the sections (#256): one for each student and section, the last
one that the pages show them, which is their final grade once the section ends. The pages of a
section calculate its grades (courses/section_average.py) from all the work of its students,
with the version of the course and the assessment scheme that the section has. This table keeps
the results, so the unit of a degree sees the grades of its students in all their courses with a
query, without loading the repo of each one, and they survive the deletion of the section or of
its repo: each row has a copy of the data of the section. They are the base of the academic
record of a student (#242). The requests that change a grade call store_grades() after their
commit, and rebuild() calculates all of them again. See "Final grades" in design/readme.adoc """
import datetime

from sqlalchemy.dialects import postgresql

from courses.course_controller import CourseController
from courses.course_section import (NO_SECTION_CODE, CourseSection, Enrollment, section_code)
from courses.grade_history import GradeHistory
from courses.material_points import UNATTEMPTED
from courses.section_average import student_grades
from db import db
from users import Progress, User

# Longest title of a course in its copy. Longer ones are cut
MAX_TITLE_LENGTH = 256

def now() -> datetime.datetime:
    """ Return the current time in UTC """
    return datetime.datetime.now(datetime.timezone.utc)

class CourseGrade(db.Model):
    """ The grade of a student in a section where they attempted something. The ones who attempted
    nothing have no row, because they have no grade yet """
    __tablename__ = 'course_grades'
    __table_args__ = (
        db.UniqueConstraint('user_id', 'section_id'),
        db.CheckConstraint('grade BETWEEN 0 AND 100', name='course_grades_grade_check'),
    )
    id = db.Column(db.Integer, primary_key=True)
    # Deleting the user deletes their grades
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    # None after the section is deleted, e.g. with the repo of its professor: the student took the
    # course anyway
    section_id = db.Column(db.Integer, db.ForeignKey('course_sections.id', ondelete='SET NULL'),
        index=True)
    # From 0 to 100, without rounding
    grade = db.Column(db.Float, nullable=False)
    # When it was calculated for the last time
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=now)
    # Copy of the data of the section (section_copy()), as its columns, for when it is deleted.
    # While it exists, use the ones of the section, which may have changed after the grade
    course_name = db.Column(db.String(64), nullable=False)
    course_title = db.Column(db.String(MAX_TITLE_LENGTH), nullable=False)
    section_code = db.Column(db.String(10), nullable=False)
    institution_id = db.Column(db.Integer, db.ForeignKey('academic_units.id', ondelete='SET NULL'))
    year = db.Column(db.Integer, nullable=False)
    term = db.Column(db.String(3), nullable=False)
    start_date = db.Column(db.Date)
    section = db.relationship(CourseSection)

def section_copy(section: CourseSection, title: str) -> dict:
    """ Return the data of the section that the grades of its students keep, as columns of
    CourseGrade, with the title of its course """
    return {
        'course_name': section.course_name,
        'course_title': (title or section.course_name)[:MAX_TITLE_LENGTH],
        'section_code': section_code(section),
        'institution_id': section.institution_id,
        'year': section.year,
        'term': section.term,
        'start_date': section.start_date,
    }

def store_grades(section_id: int, user_ids: list = None) -> bool:
    """ Calculate and store the grades of the students of the section, or only the ones of the users
    of the given ids, also of the ones who withdrew, as its pages show them, and commit them. Call
    it after the commit of what changed them, so it reads all of it. Return False, and keep the
    stored grades, if the course of the section cannot be loaded """
    students = db.select(Enrollment.user_id).where(Enrollment.section_id == section_id)
    if user_ids is not None:
        students = students.where(Enrollment.user_id.in_(user_ids))
    # Two requests that change the grade of a student at once, e.g. from two tabs, or while their
    # professor changes the assessment scheme, calculate it one after the other: the last one reads
    # the work of both. They lock the students in the same order, so they never wait for each other
    user_ids = db.session.scalars(students.order_by(Enrollment.user_id)
        .with_for_update(key_share=True)).all()
    # The request may have read it before the lock
    section = db.session.get(CourseSection, section_id, populate_existing=True) \
        if user_ids else None
    course = section and CourseController.section_course(section)
    if course:
        grades = { user_id: grade['value'] for user_id, grade
            in student_grades(section, course, user_ids).items() if grade['level'] != UNATTEMPTED }
        store_rows(grades, section_id, section_copy(section, course.title))
        # E.g. the professor deleted the score of their only task
        db.session.execute(db.delete(CourseGrade).where(CourseGrade.section_id == section_id,
            CourseGrade.user_id.in_(set(user_ids) - grades.keys())))
    # Without changes, it only unlocks the students
    db.session.commit()
    return not user_ids or bool(course)

def store_rows(grades: dict, section_id: int, copy: dict):
    """ Store the grades of the section, {user id: grade}, with the copy of its data, in the
    transaction of the request """
    if not grades:
        return
    statement = postgresql.insert(CourseGrade).values([{ 'user_id': user_id, 'grade': grade,
        'section_id': section_id, 'updated_at': now(), **copy }
        for user_id, grade in grades.items()])
    db.session.execute(statement.on_conflict_do_update(
        index_elements=['user_id', 'section_id'],
        set_={ name: statement.excluded[name] for name in ('grade', 'updated_at', *copy) }))

def store_grade(course: str, code: str, evaluation: str, grade: float):
    """ Store the last grade that the logged user got in a problem or a page of the course in the
    section of the given code (Progress.store()), and in its history, and commit them, and then
    their grade in the section. The grades without a section, the ones of the professors, are only
    in the first one """
    user_id = User.logged_id()
    is_student = bool(user_id) and code != NO_SECTION_CODE
    if is_student:
        GradeHistory.record(grade, user_id=user_id, course=course, section_code=code,
            evaluation=evaluation)
    Progress.store(course, code, evaluation, grade)
    if is_student:
        for section in Enrollment.sections_of(user_id, course):
            if section_code(section) == code:
                store_grades(section.id, [user_id])

def rebuild() -> tuple:
    """ Calculate the grades of the students of all the sections again, and return the number of
    sections and the ones whose course cannot be loaded, as '<course> <code>', which keep the grades
    that they have. So does a section that lost the repo of its course, because its professor left
    VygOJ (admin.py): without it, the exercises of its students would not count anymore """
    section_ids = db.session.scalars(db.select(CourseSection.id).where(db.or_(
        CourseSection.course_id.is_not(None),
        CourseSection.id.not_in(db.select(CourseGrade.section_id)
            .where(CourseGrade.section_id.is_not(None))))).order_by(CourseSection.id)).all()
    failed = [section_id for section_id in section_ids if not store_grades(section_id)]
    sections = db.session.scalars(db.select(CourseSection).where(CourseSection.id.in_(failed)))
    return len(section_ids), [f'{section.course_name} {section_code(section)}'
        for section in sections]
