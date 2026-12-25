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
    the nearest date to a material wins, and in the same material the one of the student. Nothing
    closes for the student before the section, also if its dates change later, and only what the
    professor opens earlier for them opens before it, and never after it """

    def __init__(self, section_dates: CourseDates, by_hand: tuple):
        """ The dates of a student with the given ones by hand (StudentDeadline.of_student()) over
        the ones of their section, at the same moment """
        super().__init__(section_dates.course, None, section_dates.now)
        self.planned = False
        self.section_dates = section_dates
        self.calendar = section_dates.calendar
        self.starts, self.deadlines, self.early = by_hand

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

    def by_hand(self, name: str) -> dict:
        """ Return the dates of the student in the material, as the columns of its row """
        return { **super().by_hand(name), 'early': name in self.early and name in self.starts }

    def set_start(self, material: vyg.Material, start: datetime.datetime | None):
        """ Open the material at the start for the student, later or earlier than the section """
        super().set_start(material, start)
        self.early = self.early - { material.name }
        usual = self.section_start(material)
        if material.name in self.starts and usual and start < usual:
            self.early = self.early | { material.name }

    def section_start(self, material: vyg.Material) -> datetime.datetime | None:
        """ Return when the material opens for the section """
        return self.section_dates.nearest_start(material, self.section_dates.starts)

    def nearest_start(self, material: vyg.Material, starts: dict) -> datetime.datetime | None:
        """ Return when the material opens for the student: never before the section, e.g. an exam
        that the section moved later than the student, unless its nearest date is an earlier one,
        which is never after the section """
        start, usual = super().nearest_start(material, starts), self.section_start(material)
        if start is None or usual is None:
            return start or usual
        return min(start, usual) if self.takes_early(material, starts) else max(start, usual)

    def takes_early(self, material: vyg.Material, starts: dict) -> bool:
        """ True if the nearest date to the material when something opens, with the given ones by
        hand, is one that is earlier for the student """
        while (material is not None and self.start_by_hand(material, starts) is None
                and (self.calendar is None or material.get_own_start() is None)):
            material = material.get_parent()
        return material is not None and material.name in starts and material.name in self.early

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

    def has_manual_start(self, material: vyg.Material) -> bool:
        """ True if the start of the student in the material changes something, unlike one that the
        section passed later """
        return super().has_manual_start(material) and self.changes_start(material)

    def has_manual_deadline(self, material: vyg.Material) -> bool:
        """ True if the deadline of the student in the material changes something, unlike one that
        the section passed later """
        return super().has_manual_deadline(material) and self.changes_finish(material)

    def extension(self, material: vyg.Material) -> dict | None:
        """ Return what the student has in the problem or page that the section does not, also by
        the dates of a section of the contents that contains it, as {date, state}, or None: when it
        opens, 'early', if it opens before the section, which has not opened it, or else its
        deadline, the last minute, 'current' or 'expired', if it closes later. The date is in ISO
        8601 """
        dates, usual = self.moments(material), self.section_start(material)
        if usual and usual > self.now and dates.start < usual:
            return { 'date': dates.start.isoformat(), 'state': 'early' }
        if dates.finish == self.least_finish(material):
            return None
        return { 'date': last_minute_text(dates.finish),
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
    """ Return the problems and pages that close later or open earlier for some students of the
    section than for the others, in the version of the course that it shows, as {user id: {name:
    extension}} (StudentDates.extension()), only the students who have some """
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
