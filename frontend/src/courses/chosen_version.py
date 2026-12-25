""" The version of a problem or page of the section that its professor or an administrator chose in
the course page (?section=<id>, #237), compared with the last version, the one that they see without
choosing. They have one solution, one grade, and one set of answers for all the versions, without
section (NO_SECTION_CODE), which are the ones of the last version: what they solve in another one
changes them only if both are graded the same. problems/problem_controller.py and
pages/page_controller.py compare them, as the ones of the two sections of a student
(courses/other_version.py). See "Version of a section" in design/readme.adoc """
from flask import current_app as app

import vyg
from courses.course_controller import CourseController
from courses.course_section import CourseSection
from courses.other_version import ComparedVersion
from repos.git_repo import GitError

class ChosenVersion(ComparedVersion):
    """ A problem or page in the version of the section that the logged user chose, and the same one
    in the last version, or why their work does not count there """

    def __init__(self, section: CourseSection, last: vyg.Material = None, obstacle: str = '',
            earlier: bool = False):
        """ The loaded material of the last version, if it has it, the obstacle that stops the work
        of the user there, if any, and whether the section shows an earlier version of the course
        than the last pull """
        # 'missing' (the last version does not have the material), 'failed' (it could not be
        # read), or 'changed' (it is graded in another way, which the controllers find out), or
        # empty if the work counts
        super().__init__(section, obstacle)
        self.last = last
        self.earlier = earlier

    @staticmethod
    def find(material: vyg.Material, code: str, load) -> 'ChosenVersion | None':
        """ Return the version of the loaded material that the logged user chose, or None if they
        see it without choosing: they are a student, whose solutions are in the section of the
        given code, or the professor or an administrator, in the last version. load(material)
        returns a material with its files loaded """
        name = material.get_course().name
        section = CourseController.chosen_section(name, code)
        if not section:
            return None
        repo_course = section.course
        earlier = not repo_course.hidden and section.commit != repo_course.commit
        # The last pull, or the version of the newest section of a course that the repo does not
        # have anymore (hidden)
        course = CourseController.find_section_version(name)[0]
        if not course:
            return ChosenVersion(section, obstacle='failed', earlier=earlier)
        if course.commit == material.get_course().commit:
            return ChosenVersion(section, material)
        found = course.find_symbol(material.name)
        if not found or not isinstance(found, type(material)):
            return ChosenVersion(section, obstacle='missing', earlier=earlier)
        try:
            return ChosenVersion(section, load(found), earlier=earlier)
        except GitError:
            app.logger.exception('could not load %s in the last version of %s', material.name, name)
            return ChosenVersion(section, obstacle='failed', earlier=earlier)

    def last_url(self) -> str | None:
        """ Return the URL of the material in the last version, or None if it is the version of the
        section, or if it does not have the material """
        course = self.last and self.last.get_course()
        return self.last.build_url() if course and course.commit != self.section.commit else None
