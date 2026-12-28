""" Which versions of a course the logged user sees without being its student (#176). The owner of
its repo and the administrators see its last pull, with its drafts, and choose the version of any of
its sections. The other professors of its sections only see the versions of the sections that they
teach, without the drafts, as the students do. See "Professors of a section" in
design/readme.adoc """
import functools

from courses.course_section import (NO_SECTION_CODE, CourseSection, commit_section,
    course_sections, section_code)
from courses.repo_course import RepoCourse
from users import User, has_role

class CourseViewer:
    """ What the logged user, who is not a student of the course, sees of it """

    def __init__(self, repo_course: RepoCourse | None):
        """ The logged user in the given course, or in none, where they see nothing """
        self.repo_course = repo_course
        self.user_id = User.logged_id()

    @staticmethod
    def of(name: str) -> 'CourseViewer':
        """ Return the logged user in the course of the given name """
        return CourseViewer(RepoCourse.find(name))

    @property
    def is_owner(self) -> bool:
        """ Whether the course is in a repo of the user """
        return bool(self.repo_course and self.user_id
            and self.repo_course.owned_by(self.user_id))

    @functools.cached_property
    def taught(self) -> list:
        """ The sections of the course that the user teaches, none if they are not a professor
        anymore """
        if not self.repo_course or not self.user_id or not has_role('professor'):
            return []
        return course_sections(self.repo_course.id, self.user_id)

    def taught_codes(self) -> list:
        """ Return the codes of the sections of the course that the user teaches """
        return [section_code(section) for section in self.taught]

    def sees_every_version(self) -> bool:
        """ True if the user sees the last pull of the course, its drafts, and the version of any of
        its sections """
        return self.is_owner or bool(self.repo_course and has_role('admin'))

    def sees_whole_course(self) -> bool:
        """ True if the user may see the course without a section, as its last pull left it, unless
        the repo does not have it anymore """
        return self.sees_every_version() and not self.repo_course.hidden

    def sections(self) -> list:
        """ Return the sections of the course whose version the user may choose """
        return (course_sections(self.repo_course.id) if self.sees_every_version()
            else self.taught)

    def find_section(self, section_id: int) -> CourseSection | None:
        """ Return the section of the given id, or None if it is not one of sections() """
        section = CourseSection.find(section_id)
        if not section or not self.repo_course or section.course_id != self.repo_course.id:
            return None
        return section if self.sees_every_version() or section in self.taught else None

    def commit_section(self, commit: str) -> CourseSection | None:
        """ Return one of sections() that shows the commit, or None """
        if self.sees_every_version():
            return commit_section(self.repo_course.id, commit)
        return next((section for section in self.taught if section.commit == commit), None)

def hides_drafts(course_name: str, code: str) -> bool:
    """ Return whether the logged user, whose solutions in the course of the given name are in the
    section of the given code (CourseController.find_course_version()), does not see its drafts: the
    students of a section, and its professors who do not own the repo of the course. In the review
    of a student, the code is the one of their section, where they do not see them """
    return code != NO_SECTION_CODE or not CourseViewer.of(course_name).sees_every_version()
