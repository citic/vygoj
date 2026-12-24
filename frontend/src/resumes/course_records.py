""" What VygOJ adds to the résumé of a user (resumes/resume.py): the courses that they took, with
their credits and their grade, and the courses that they taught. They come from the sections of the
database and from the version of the course of each one, so they are always up to date, and the
user does not write them """
import datetime
import typing

from courses.course_controller import CourseController
from courses.course_section import CourseSection, section_code
from courses.section_calendar import today
from users import Progress

class CourseRecord(typing.NamedTuple):
    """ A course in the résumé of a user who took it or taught it in a section """
    section: CourseSection
    # The version of the course of the section (vyg.Course), or None if it cannot be read
    course: typing.Any
    # The grade of the student in the section (grade_summary() of courses/section_grade.py), only
    # once it ended, since the grade changes until then. VygOJ has no final grades yet (#242)
    grade: dict | None = None

    def ended(self) -> bool:
        """ Return whether the lessons of the section ended. One without an end date never does """
        return has_ended(self.section)

def has_ended(section: CourseSection) -> bool:
    """ Return whether the end date of the section, if any, has passed """
    return section.end_date is not None and section.end_date < today()

def newest_first(sections: list) -> list:
    """ Return the sections from the last one that ended or started to the first one. The ones
    without dates are sorted by their year """
    def order(section: CourseSection) -> tuple:
        first_day = datetime.date(section.year or datetime.MINYEAR, 1, 1)
        end = section.end_date or section.start_date or first_day
        return (section.end_date is None and section.start_date is not None, end,
            section.start_date or first_day, section.term, section.id)
    return sorted(sections, key=order, reverse=True)

def courses_taken(user_id: int) -> list:
    """ Return the academic record of the user: the courses where they are enrolled, the newest
    first, with their grade in the ones that ended (CourseRecord) """
    records = []
    for section in newest_first(CourseSection.enrolled_by(user_id)):
        course = CourseController.load_course(section.course, section)
        grade = None
        if course and has_ended(section):
            code = section_code(section)
            grades = Progress.of_users(course.name, code, [user_id]).get(user_id, {})
            grade = CourseController.grade_of(course, section, code, grades, user_id)[2]
        records.append(CourseRecord(section, course, grade))
    return records

def courses_taught(user_id: int) -> list:
    """ Return the sections of the courses of the user as their professor, the newest first
    (CourseRecord), without the ones that have no students, e.g. to try a course """
    sections = CourseSection.taught_by(user_id)
    students = CourseSection.student_counts(sections)
    # The last version of each course, instead of the one of each section, since only its title is
    # shown, and a professor may have many sections
    return [CourseRecord(section, CourseController.load_course(section.course))
        for section in newest_first([section for section in sections
            if students.get(section.id)])]
