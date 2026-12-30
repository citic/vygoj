""" The deadlines of the menu of the header (#250): the exercises that the logged user has not
passed and that close soon, in the sections where they are enrolled, with their extensions
(courses/student_dates.py). It has only the courses that they see as a student, in the version and
with the dates of the pages. See "Menu of deadlines" in design/readme.adoc """
import datetime
import typing

import flask

import vyg
from courses.course_contents import list_materials
from courses.course_controller import CourseController
from courses.course_section import NO_SECTION_CODE, CourseSection, Enrollment
from courses.material_dates import SOON, CourseDates, ShownDates
from courses.material_points import GRADE_LEVELS, course_values
from courses.section_calendar import today
from courses.student_dates import dates_for
from db import db
from users import Progress, User

# The most time left of the deadlines of the menu, which its title tells (deadline_menu.html)
MAX_LEFT = datetime.timedelta(days=14)
# Most rows of the menu, the first ones that close. It tells how many it leaves out
MAX_DEADLINES = 30

class Deadline(typing.NamedTuple):
    """ An exercise that closes soon for the user """
    finish: datetime.datetime
    course: vyg.Course
    # The number of the exercise in the course page, and its problem or page
    number: str
    material: vyg.Material
    dates: CourseDates

    def is_soon(self) -> bool:
        """ True if its deadline is near, so the header counts it """
        return self.finish - self.dates.now <= SOON

    def is_open(self) -> bool:
        """ True if the user may solve it now, or False before it opens, e.g. an exam """
        return self.dates.access(self.material) == 'solve'

    def shown(self) -> ShownDates:
        """ Return its dates, as the menu shows them """
        return self.dates.shown(self.material)

class DeadlineMenu:
    """ The exercises that a user has not passed and that close soon, in the order in which they
    close """

    def __init__(self, user_id: int, now: datetime.datetime = None):
        """ Find the ones of the logged user, of the given id, at the moment now (this one by
        default), the same one for every course """
        self.user_id = user_id
        self.now = now or datetime.datetime.now(datetime.timezone.utc)
        # The sort keeps the order of the courses and their contents in the ones of the same time
        self.deadlines = sorted((deadline for name in enrolled_courses(user_id)
            for deadline in self.find(name)), key=lambda deadline: deadline.finish)

    def find(self, name: str) -> list:
        """ Return the deadlines of the course of the given name, none if the user does not see it
        as a student, e.g. because they also teach it, or only reads it, in an archived section """
        _, section, code = CourseController.course_view(name)
        if section is None or code == NO_SECTION_CODE or section.is_archived(self.now):
            return []
        course = CourseController.section_course(section)
        if course is None:
            return []
        dates = dates_for(course, section, self.user_id, self.now)
        deadlines = []
        for number, material in list_materials(course.contents):
            finish = dates.moments(material).finish
            if finish is not None and self.now < finish <= self.now + MAX_LEFT:
                deadlines.append(Deadline(finish, course, number, material, dates))
        return without_passed(course, code, deadlines)

    def count(self) -> int:
        """ Return how many of them have a deadline that is near, for the header """
        return sum(deadline.is_soon() for deadline in self.deadlines)

    def groups(self) -> tuple:
        """ Return the first MAX_DEADLINES deadlines, as the ones that are near and the others """
        rows = self.deadlines[:MAX_DEADLINES]
        return ([deadline for deadline in rows if deadline.is_soon()],
            [deadline for deadline in rows if not deadline.is_soon()])

    def left_out(self) -> int:
        """ Return how many deadlines groups() leaves out """
        return max(len(self.deadlines) - MAX_DEADLINES, 0)

def without_passed(course: vyg.Course, code: str, deadlines: list) -> list:
    """ Return the deadlines of the course without the ones of the exercises that the logged user
    passed in the section of the given code, nor of what they do not solve: drafts, which they do
    not see, and pages without questions, which have no grade """
    if not deadlines:
        return []
    values = course_values(course, [deadline.material for deadline in deadlines])
    grades = Progress.load(course.name, code)
    return [deadline for deadline in deadlines if values[deadline.material.name].points > 0
        and grades.get(deadline.material.name, 0) < GRADE_LEVELS['passed']]

def open_enrollments(user_id):
    """ Return the SQL query of the names of the courses of the sections where the user of the given
    id, or column with it, is enrolled, without the archived ones, where nothing is due """
    return (db.select(CourseSection.course_name).join(Enrollment.section)
        .where(Enrollment.user_id == user_id, Enrollment.is_active(),
            db.or_(CourseSection.archive_date.is_(None), CourseSection.archive_date > today())))

def enrolled_courses(user_id: int) -> list:
    """ Return the names of the courses of open_enrollments(), once each, in order """
    return sorted(set(db.session.scalars(open_enrollments(user_id))))

def header_user():
    """ Return what the header of every page needs from the database about the logged user, in one
    query, as a row with their id, for the link to their page, and whether they are enrolled in a
    section (is_student), whatever their roles are, so they have the menu of deadlines. None if
    nobody is logged in """
    user = flask.session.get('user')
    return user and db.session.execute(
        db.select(User.id, open_enrollments(User.id).exists().label('is_student'))
            .where(User.username == user.get('email'))).first()
