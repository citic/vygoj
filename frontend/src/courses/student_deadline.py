""" The dates that the professor of a section sets for one of its students (#234): the extensions of
the deadlines, e.g. of a student who was sick, and when the materials open, which only changes with
the deadlines that shift together (courses/deadline_shift.py). The other dates of the student are
the ones of the section (StudentDates of courses/student_dates.py joins both). No reason is stored,
since it may be about the health of the student. See "Extensions for a student" in
design/readme.adoc """
from courses.section_deadline import DatesByHand, dates_by_name
from db import db

class StudentDeadline(DatesByHand, db.Model):
    """ The dates of a material of the course for a student of a section """
    __tablename__ = 'student_deadlines'
    __table_args__ = (db.UniqueConstraint('section_id', 'user_id', 'material'),
        db.CheckConstraint('start IS NOT NULL OR deadline IS NOT NULL',
            name='student_deadlines_dates_check'))
    # The section and the student. Deleting any of them deletes the dates. A student who goes to
    # another section has the dates of that one
    section_id = db.Column(db.Integer, db.ForeignKey('course_sections.id', ondelete='CASCADE'),
        nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False,
        index=True)

    @staticmethod
    def of_student(section_id: int, user_id: int) -> tuple:
        """ Return the own dates of the student of the given id in the section (dates_by_name()) """
        return StudentDeadline.load(section_id=section_id, user_id=user_id)

    @staticmethod
    def of_section(section_id: int) -> dict:
        """ Return the own dates of every student of the section who has some, as {user id:
        dates_by_name()} """
        rows = {}
        for row in db.session.execute(db.select(StudentDeadline.user_id, StudentDeadline.material,
                StudentDeadline.start, StudentDeadline.deadline).filter_by(section_id=section_id)):
            rows.setdefault(row.user_id, []).append(row)
        return { user_id: dates_by_name(own) for user_id, own in rows.items() }

    @staticmethod
    def store(section_id: int, user_id: int, dates: dict):
        """ Set the own dates of the student in the materials (DatesByHand.replace()) """
        StudentDeadline.replace(dates, section_id=section_id, user_id=user_id)
