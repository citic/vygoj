""" The version of a problem or page of the section that its professor or an administrator chose in
the course page (?section=<id>, #237), or of the repo that they chose if several ones have the
course (?repo=<id>, #176), compared with the one that they see without choosing: the last version,
or the one of a section for the professors who do not own a repo with the course, who do not see
the last one. They have one solution, one grade, and one set of answers for all
the versions, without section (NO_SECTION_CODE), which are the ones of that version: what they solve
in another one changes them only if both are graded the same. problems/problem_controller.py and
pages/page_controller.py compare them, as the ones of the two sections of a student
(courses/other_version.py). See "Version of a section" in design/readme.adoc """
from flask import current_app as app
from flask_babel import gettext

import vyg
from courses.course_controller import CourseController, load_view, version_view
from courses.course_section import CourseSection
from courses.course_viewer import CourseViewer
from courses.other_version import ComparedVersion
from courses.repo_course import RepoCourse
from repos.git_repo import GitError

class ChosenVersion(ComparedVersion):
    """ A problem or page in the version that the logged user chose, of a section or of a repo, and
    the same one in the version that they see without choosing (the usual one), or why their work
    does not count there """

    def __init__(self, chosen: CourseSection | RepoCourse,
            usual_version: CourseSection | RepoCourse, usual: vyg.Material = None,
            obstacle: str = ''):
        """ The chosen version, the usual one (CourseViewer.usual_version()), the loaded material of
        the latter, if it has it, and the obstacle that stops the work of the user there, if any """
        # 'missing' (the usual version does not have the material), 'failed' (it could not be
        # read), or 'changed' (it is graded in another way, which the controllers find out), or
        # empty if the work counts
        super().__init__(chosen if isinstance(chosen, CourseSection) else None, obstacle)
        self.chosen = chosen
        self.usual_version = usual_version
        self.usual = usual

    @property
    def earlier(self) -> bool:
        """ Whether the section shows an earlier version of the course than the last pull """
        if self.section is None:
            return False
        repo_course = self.section.course
        return not repo_course.hidden and self.section.commit != repo_course.commit

    def usual_name(self) -> str:
        """ Return the name of the usual version, to write it in the middle of a sentence """
        if isinstance(self.usual_version, CourseSection):
            return gettext('the version of section %(number)s',
                number=self.usual_version.padded_number())
        chosen = self.section.course if self.section else self.chosen
        if chosen == self.usual_version:
            return gettext('the last version')
        return gettext('the last version of the repository %(repo)s',
            repo=self.usual_version.repo.folder)

    @staticmethod
    def find(material: vyg.Material, code: str, load) -> 'ChosenVersion | None':
        """ Return the version of the loaded material that the logged user chose, or None if they
        see it without choosing: they are a student, whose solutions are in the section of the
        given code, or a professor or an administrator, in the usual version. load(material)
        returns a material with its files loaded """
        name = material.get_course().name
        chosen = CourseController.chosen_version(name, code)
        # The last pull of a repo, or the version of a section: of who does not own a repo with the
        # course, or the newest one of a course that the repo does not have anymore (hidden)
        usual_version = CourseViewer(name).usual_version() if chosen else None
        if usual_version is None or (chosen == usual_version
                and not isinstance(chosen, CourseSection)):
            return None
        course = load_view(*version_view(usual_version))[0]
        if not course:
            return ChosenVersion(chosen, usual_version, obstacle='failed')
        if course.commit == material.get_course().commit:
            return ChosenVersion(chosen, usual_version, material)
        found = course.find_symbol(material.name)
        if not found or not isinstance(found, type(material)):
            return ChosenVersion(chosen, usual_version, obstacle='missing')
        try:
            return ChosenVersion(chosen, usual_version, load(found))
        except GitError:
            app.logger.exception('could not load %s in the usual version of %s', material.name,
                name)
            return ChosenVersion(chosen, usual_version, obstacle='failed')

    def usual_url(self) -> str | None:
        """ Return the URL of the material in the usual version, or None if it is the version of
        the section, or if it does not have the material """
        course = self.usual and self.usual.get_course()
        return self.usual.build_url() if course and course.commit != self.chosen.commit else None
