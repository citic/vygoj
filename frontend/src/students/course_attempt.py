""" The times that the students took the courses of an institution (#256): each section where they
are or were enrolled, with their grade in it (courses/course_grade.py), and the ones that were
deleted, which only the grade remembers. The unit of a degree sees the last grade of its
students in each course of their study plan (students/plan_progress.py). See "Grades of the
students of the degrees" in design/readme.adoc """
import dataclasses
import datetime

from courses.course_grade import CourseGrade
from courses.course_section import CourseSection, Enrollment, section_code
from courses.material_points import GRADE_LEVELS
from courses.section_audience import REGULAR
from db import db
from degrees.plan_course import bare_code

# States of an attempt: the section goes on, or it ended, and the student passed the course, failed
# it, or has no grade, because they attempted nothing or its professors graded nothing in VygOJ
CURRENT, PASSED, FAILED, UNGRADED = 'current', 'passed', 'failed', 'ungraded'

@dataclasses.dataclass(frozen=True)
class CourseAttempt:
    """ A time that a student took a course """
    user_id: int
    # The grade of the student in the section, from 0 to 100, or None while they have none
    grade: float | None
    # The row with the name of the course, the year, term, and start date of the section: its own
    # one, or, if it was deleted, the grade, which has a copy of them
    data: CourseSection | CourseGrade

    @property
    def section(self) -> CourseSection | None:
        """ The section, or None if it was deleted """
        return self.data if isinstance(self.data, CourseSection) else None

    @property
    def id(self) -> str:
        """ What tells the attempt from the other ones of its student in a page, e.g. section_12, or
        grade_5 if the section was deleted """
        return f'{"section" if self.section else "grade"}_{self.data.id}'

    def code(self) -> str:
        """ Return the code of the section, e.g. 2026b11002 """
        return section_code(self.section) if self.section else self.data.section_code

    def short_code(self) -> str:
        """ Return the part of the code of the section that tells when it was, e.g. 26b, the second
        term of 2026, or its number if it has no year, e.g. 001 """
        code = self.code()
        return code[2:5] if self.data.year else code[-3:]

    def is_current(self) -> bool:
        """ True if the section goes on """
        return self.section is not None and not self.section.has_ended()

    def state(self) -> str:
        """ Return the state of the attempt """
        if self.is_current():
            return CURRENT
        if self.grade is None:
            return UNGRADED
        return PASSED if self.grade >= GRADE_LEVELS['passed'] else FAILED

def section_order(data: CourseSection | CourseGrade) -> tuple:
    """ Return the key that sorts the sections of the attempts, or the copies of the deleted ones,
    from the first one that started to the last """
    first_day = datetime.date(data.year or datetime.MINYEAR, 1, 1)
    return data.start_date or first_day, data.id if isinstance(data, CourseSection) else 0

def course_taken(data: CourseSection | CourseGrade, courses: dict) -> int | None:
    """ Return the id of the course of a section, or of the copy of a deleted one, among the given
    ones (course_index()), or None if it is not one of them: the one that the unit offered, or else,
    in the sections that the professors offer by themselves, the one with the code of theirs,
    however they write it """
    offered_id = data.offered_course_id if isinstance(data, CourseSection) else None
    return courses.get(offered_id) or courses.get(bare_code(data.course_name))

def course_index(courses: list) -> dict:
    """ Return the ids of the courses (InstitutionCourse) by themselves and by their codes, for
    course_taken() """
    return { key: course.id for course in courses for key in (course.id, bare_code(course.code)) }

def attempts_of(user_ids, institution_id: int, options: tuple = ()) -> list:
    """ Return the attempts of the users, given their ids or a query of them, in the courses of the
    institution of the given id, from the first one that started to the last. The sections that they
    withdrew from, and the ones of the complementary and free courses, which are of no study plan,
    are left out. The
    options of the query load what the caller needs of all the sections at once """
    enrolled = db.session.execute(db.select(Enrollment.user_id, CourseGrade.grade, CourseSection)
        .join(CourseSection, CourseSection.id == Enrollment.section_id)
        .outerjoin(CourseGrade, db.and_(CourseGrade.section_id == Enrollment.section_id,
            CourseGrade.user_id == Enrollment.user_id))
        .where(Enrollment.user_id.in_(user_ids), Enrollment.is_active(),
            CourseSection.institution_id == institution_id, CourseSection.kind == REGULAR)
        .options(*options))
    deleted = db.session.scalars(db.select(CourseGrade).where(CourseGrade.user_id.in_(user_ids),
        CourseGrade.section_id.is_(None), CourseGrade.institution_id == institution_id))
    attempts = [*(CourseAttempt(*row) for row in enrolled),
        *(CourseAttempt(record.user_id, record.grade, record) for record in deleted)]
    # Many students share each section, whose key is the same for all of them
    order = { data: section_order(data) for data in { attempt.data for attempt in attempts } }
    return sorted(attempts, key=lambda attempt: order[attempt.data])

def attempts_by_course(attempts: list, courses: list) -> dict:
    """ Return the attempts in the given courses (InstitutionCourse), in their order, as {(user id,
    course id): [attempts]} """
    index, found = course_index(courses), {}
    taken = { data: course_taken(data, index) for data in { attempt.data for attempt in attempts } }
    for attempt in attempts:
        if (course_id := taken[attempt.data]) is not None:
            found.setdefault((attempt.user_id, course_id), []).append(attempt)
    return found
