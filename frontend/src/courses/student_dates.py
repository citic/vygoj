""" The dates of the materials of a course for a student of a section (#234): the ones of the
section, and over them the ones that its professor set for the student
(courses/student_deadline.py). The pages of the student and their professor, the access to the
materials (courses/material_access.py), and the shift of the deadlines
(courses/deadline_shift.py) take them as the dates of a section. See "Extensions for a student" in
design/readme.adoc """
import datetime

import vyg

from courses.course_contents import list_materials
from courses.course_section import CourseSection
from courses.material_dates import CourseDates, last_minute_text
from courses.student_deadline import StudentDeadline

class StudentDates(CourseDates):
    """ The dates of the materials of a version of a course for a student of a section. Its dates by
    hand (starts and deadlines) are only the ones of the student: the automatic ones, where the
    student goes back without them, are the ones of the section, also by hand. As in the section,
    the nearest date to a material wins, and in the same material the one of the student. The
    student never closes nor opens before the section, also if its dates change later """

    def __init__(self, section_dates: CourseDates, by_hand: tuple):
        """ The dates of a student with the given ones by hand (StudentDeadline.of_student()) over
        the ones of their section, at the same moment """
        super().__init__(section_dates.course, None, section_dates.now)
        self.planned = False
        self.section_dates = section_dates
        self.calendar = section_dates.calendar
        self.starts, self.deadlines = by_hand

    @staticmethod
    def of_student(course: vyg.Course, section: CourseSection, user_id: int,
            now: datetime.datetime = None) -> 'StudentDates':
        """ Return the stored dates of the student of the given id in the section, which shows the
        given version of the course, at the moment now (this one by default) """
        return StudentDates(CourseDates(course, section, now),
            StudentDeadline.of_student(section.id, user_id))

    def start_by_hand(self, material: vyg.Material, starts: dict) -> datetime.datetime | None:
        """ Return when the material opens by hand, for the student or else for the section """
        return starts.get(material.name) or self.section_dates.starts.get(material.name)

    def deadline_by_hand(self, material: vyg.Material, deadlines: dict) \
            -> datetime.datetime | None:
        """ Return the deadline by hand of the material, for the student or else for the section """
        return deadlines.get(material.name) or self.section_dates.deadlines.get(material.name)

    def nearest_start(self, material: vyg.Material, starts: dict) -> datetime.datetime | None:
        """ Return when the material opens for the student, but never before the section, e.g. an
        exam that the section moved later than the student """
        start = super().nearest_start(material, starts)
        least = self.section_dates.nearest_start(material, self.section_dates.starts)
        return max(start, least) if start and least else start or least

    def nearest_finish(self, material: vyg.Material, deadlines: dict) -> datetime.datetime | None:
        """ Return the nearest date to the material when something closes for the student """
        return self.bounded_finish(material, super().nearest_finish(material, deadlines))

    def finish(self, material: vyg.Material, deadlines: dict) -> datetime.datetime | None:
        """ Return when the material closes for the student. A section of the contents may close
        after the date that it gives, with its last activity """
        return latest(super().finish(material, deadlines), self.least_finish(material))

    def bounded_finish(self, material: vyg.Material, finish: datetime.datetime | None) \
            -> datetime.datetime | None:
        """ Return the finish, or the one that the section gives to the material if it is later """
        return latest(finish, self.section_dates.nearest_finish(material,
            self.section_dates.deadlines))

    def least_finish(self, material: vyg.Material) -> datetime.datetime | None:
        """ Return when the material closes for the section """
        return self.section_dates.finish(material, self.section_dates.deadlines)

    def accepts_deadline(self, material: vyg.Material) -> bool:
        """ True if the professor may extend the deadline of the material for the student: it has
        one in the section """
        return super().accepts_deadline(material) and self.least_finish(material) is not None

    def is_manual(self, material: vyg.Material) -> bool:
        """ True if the student has an extension in the material: dates of their own that change
        something, not the ones that the section passed later """
        return super().is_manual(material) and (self.changes_start(material)
            or self.changes_finish(material))

    def extension(self, material: vyg.Material) -> dict | None:
        """ Return the extension of the problem or page, also the one of a section of the contents
        that contains it, if it closes later for the student than for the section: its deadline, the
        last minute in ISO 8601, and its state, 'current' or 'expired', as {deadline, state}, or
        None """
        dates = self.moments(material)
        if dates.finish == self.least_finish(material):
            return None
        return { 'deadline': last_minute_text(dates.finish),
            'state': 'expired' if self.state(dates) == 'closed' else 'current' }

def latest(finish: datetime.datetime | None, other: datetime.datetime | None) \
        -> datetime.datetime | None:
    """ Return the latest finish of both, or None if one of them never closes """
    return None if None in (finish, other) else max(finish, other)

def dates_for(course: vyg.Course, section: CourseSection | None, student_id: int | None,
        now: datetime.datetime = None) -> CourseDates:
    """ Return the dates of the version of the course in its section for the student of the given
    id, or the ones of the section for who is not its student (None), or the plan of the course
    without a section, at the moment now (this one by default) """
    if section is None or student_id is None:
        return CourseDates(course, section, now)
    return StudentDates.of_student(course, section, student_id, now)

def student_extensions(course: vyg.Course, section: CourseSection) -> dict:
    """ Return the problems and pages that close later for some students of the section than for the
    others, in the version of the course that it shows, as {user id: {name: extension}}
    (StudentDates.extension()), only the students who have some """
    own_dates = StudentDeadline.of_section(section.id)
    if not own_dates:
        return {}
    materials = [material for _, material in list_materials(course.contents)]
    section_dates = CourseDates(course, section)
    students = {}
    for user_id, by_hand in own_dates.items():
        dates = StudentDates(section_dates, by_hand)
        extensions = { material.name: extension for material in materials
            if (extension := dates.extension(material)) }
        if extensions:
            students[user_id] = extensions
    return students
