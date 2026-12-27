""" The version of a problem or page in the other section of a student who takes two sections of its
course at once (#244), where what they solve in the section that they see also counts, if the
material is graded the same there. Each section applies its own dates, with the extensions of the
student. problems/problem_controller.py and pages/page_controller.py compare both versions and
store the work in both sections. See "Work in both sections" in design/readme.adoc """
import datetime

from flask import current_app as app

import vyg
from courses.course_controller import CourseController
from courses.course_section import NO_SECTION_CODE, CourseSection, section_code
from courses.material_dates import ShownTime
from courses.repo_course import RepoCourse
from courses.student_dates import dates_for
from courses.student_sections import StudentSections
from problems.problem_loader import is_kept_from_students
from repos.git_repo import GitError
from users import User

class ComparedVersion:
    """ Another version of a problem or page that the logged user solves, in which their work may
    count too, or why it does not """

    def __init__(self, section: CourseSection, obstacle: str = ''):
        """ The section that the subclass compares, and the obstacle that stops the work of the
        user in the other version, or empty if the work counts """
        self.section = section
        self.obstacle = obstacle
        # What of the material counts there, the languages of a problem or the names of the
        # questions of a page, and whether it is only a part of them (share())
        self.shared = []
        self.partial = False

    def share(self, names: list, total: int):
        """ Set what of the material counts in the other version: the given languages or questions
        of the total ones, which are graded the same in both, or none """
        self.shared = names
        self.partial = len(names) < total
        if not names:
            self.obstacle = 'changed'

    def counts(self) -> bool:
        """ True if the work of the user in the material counts in the other version too """
        return not self.obstacle

class OtherVersion(ComparedVersion):
    """ A problem or page in the other section of the logged user, or why their work does not count
    there """

    def __init__(self, section: CourseSection, material: vyg.Material = None, obstacle: str = '',
            moment: ShownTime = None):
        """ The loaded material of the version of the course of the section, if it has it, and the
        obstacle that stops the work of the user there, if any, with the moment when the material
        opens or closed """
        # 'archived' (the section, #96), 'ended' (its lessons), 'missing' (it has no such material),
        # 'waiting' or 'closed' (by its dates), 'failed' (git could not read it), or 'changed' (it
        # is graded in another way, which the controllers find out), or empty if the work counts
        super().__init__(section, obstacle)
        self.code = section_code(section)
        self.material = material
        self.moment = moment

    @staticmethod
    def find(material: vyg.Material, code: str, load,
            now: datetime.datetime = None) -> 'OtherVersion | None':
        """ Return the version of the material in the other section of the logged user, at the
        moment now (this one by default), or None if they take only the section of the given code,
        where they solve the material. load(material) returns a material with its files loaded """
        section = other_section(material.get_course().name, code)
        if not section:
            return None
        if section.is_archived(now):
            return OtherVersion(section, obstacle='archived')
        if section.has_ended():
            return OtherVersion(section, obstacle='ended')
        try:
            found = find_version(material, section, load)
        except GitError:
            app.logger.exception('could not load %s in the section %s', material.name,
                section_code(section))
            return OtherVersion(section, obstacle='failed')
        if not found:
            return OtherVersion(section, obstacle='missing')
        return OtherVersion(section, found, *closing(found, section, now))

def other_section(course_name: str, code: str) -> CourseSection | None:
    """ Return the section of the course that the logged user takes at once with the one of the
    given code, or None if they take only one, or none (NO_SECTION_CODE) """
    if code == NO_SECTION_CODE:
        return None
    repo_course = RepoCourse.find(course_name)
    student = StudentSections.of_course(User.logged_id(), repo_course.id) if repo_course else None
    section = student and student.other()
    # The user may have entered the other section while this request was on its way
    return section if section and section_code(section) != code else None

def closing(material: vyg.Material, section: CourseSection, now: datetime.datetime | None) -> tuple:
    """ Return why the dates of the material in the section stop the logged user at the moment now
    (this one by default), 'waiting' or 'closed', and the moment when it opens or closed, or ('',
    None) if it is open """
    dates = dates_for(material.get_course(), section, User.logged_id(), now)
    state = dates.state(dates.moments(material))
    if state not in ('waiting', 'closed'):
        return '', None
    shown = dates.shown(material)
    return state, shown.start if state == 'waiting' else shown.finish

def find_version(material: vyg.Material, section: CourseSection, load) -> vyg.Material | None:
    """ Return the material of the same name and class in the version of the course that the section
    shows, loaded by load(), or None if it has none, or only a draft, which its students must not
    find out. Raise GitError if git fails """
    course = CourseController.load_course(section.course, section)
    found = course.find_symbol(material.name) if course else None
    if not found or not isinstance(found, type(material)):
        return None
    loaded = load(found)
    return None if isinstance(loaded, vyg.Problem) and is_kept_from_students(loaded) else loaded
