""" The version of a problem or page of the section that its professor or an administrator chose in
the course page (?section=<id>, #237), compared with the one that they see without choosing: the
last version, or the one of a section for the professors who do not own the repo of the course, who
do not see the last one (#176). They have one solution, one grade, and one set of answers for all
the versions, without section (NO_SECTION_CODE), which are the ones of that version: what they solve
in another one changes them only if both are graded the same. problems/problem_controller.py and
pages/page_controller.py compare them, as the ones of the two sections of a student
(courses/other_version.py). See "Version of a section" in design/readme.adoc """
from flask import current_app as app
from flask_babel import gettext

import vyg
from courses.course_controller import CourseController
from courses.course_section import CourseSection
from courses.course_viewer import CourseViewer
from courses.other_version import ComparedVersion
from repos.git_repo import GitError

class ChosenVersion(ComparedVersion):
    """ A problem or page in the version of the section that the logged user chose, and the same one
    in the version that they see without choosing (the usual one), or why their work does not count
    there """

    def __init__(self, section: CourseSection, usual_section: CourseSection | None,
            usual: vyg.Material = None, obstacle: str = ''):
        """ The chosen section, the one of the usual version (None for the last pull), the loaded
        material of the usual version, if it has it, and the obstacle that stops the work of the
        user there, if any """
        # 'missing' (the usual version does not have the material), 'failed' (it could not be
        # read), or 'changed' (it is graded in another way, which the controllers find out), or
        # empty if the work counts
        super().__init__(section, obstacle)
        self.usual_section = usual_section
        self.usual = usual

    @property
    def earlier(self) -> bool:
        """ Whether the section shows an earlier version of the course than the last pull """
        repo_course = self.section.course
        return not repo_course.hidden and self.section.commit != repo_course.commit

    def usual_name(self) -> str:
        """ Return the name of the usual version, to write it in the middle of a sentence """
        if self.usual_section is None or CourseViewer(
                self.section.course).sees_every_version():
            return gettext('the last version')
        return gettext('the version of section %(number)s',
            number=self.usual_section.padded_number())

    @staticmethod
    def find(material: vyg.Material, code: str, load) -> 'ChosenVersion | None':
        """ Return the version of the loaded material that the logged user chose, or None if they
        see it without choosing: they are a student, whose solutions are in the section of the
        given code, or a professor or an administrator, in the usual version. load(material)
        returns a material with its files loaded """
        name = material.get_course().name
        section = CourseController.chosen_section(name, code)
        if not section:
            return None
        # The last pull, the version of the newest section of a course that the repo does not have
        # anymore (hidden), or the one of a section of a professor who does not own the repo
        course, usual_section, _ = CourseController.find_section_version(name)
        if not course:
            usual_section = CourseController.course_view(name)[1]
            return ChosenVersion(section, usual_section, obstacle='failed')
        if course.commit == material.get_course().commit:
            return ChosenVersion(section, usual_section, material)
        found = course.find_symbol(material.name)
        if not found or not isinstance(found, type(material)):
            return ChosenVersion(section, usual_section, obstacle='missing')
        try:
            return ChosenVersion(section, usual_section, load(found))
        except GitError:
            app.logger.exception('could not load %s in the usual version of %s', material.name,
                name)
            return ChosenVersion(section, usual_section, obstacle='failed')

    def usual_url(self) -> str | None:
        """ Return the URL of the material in the usual version, or None if it is the version of
        the section, or if it does not have the material """
        course = self.usual and self.usual.get_course()
        return self.usual.build_url() if course and course.commit != self.section.commit else None
