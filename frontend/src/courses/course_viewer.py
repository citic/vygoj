""" Which versions of a course the logged user sees without being its student (#176). Several repos
may have the course. The owner of a repo and the administrators see its last pull, with its drafts,
and choose the version of any section that shows it. The other professors of the sections only see
the versions of the ones that they teach, without the drafts, as the students do. See "Professors
of a section" and "A course in several repositories" in design/readme.adoc """
import functools

import vyg
from courses.course_section import (NO_SECTION_CODE, CourseSection, course_sections,
    current_section, section_code)
from courses.repo_course import RepoCourse
from users import User, has_role

class CourseViewer:
    """ What the logged user, who is not a student of the course of a name, sees of it, in every
    repo that has it """

    def __init__(self, name: str):
        """ The logged user in the course of the given name. Visitors see nothing """
        self.name = name
        self.user_id = User.logged_id()

    @functools.cached_property
    def courses(self) -> list:
        """ The rows of the course, one for each repo that has it (RepoCourse.named()) """
        return RepoCourse.named(self.name) if self.user_id else []

    @functools.cached_property
    def owned(self) -> list:
        """ The rows of the course in the repos of the user """
        return [repo_course for repo_course in self.courses if repo_course.owned_by(self.user_id)]

    @functools.cached_property
    def taught(self) -> list:
        """ The sections of the course that the user teaches, also the ones without a repo, none if
        they are not a professor anymore """
        if not self.user_id or not has_role('professor'):
            return []
        return course_sections(self.name, self.user_id)

    def taught_codes(self, course: vyg.Course) -> list:
        """ Return the codes of the sections that the user teaches with the repo of the loaded
        course """
        return [section_code(section) for section in self.taught
            if section.course is not None and section.course.repo_path() == course.repo]

    def owns(self, version: CourseSection | RepoCourse) -> bool:
        """ True if the version is of a repo of the user """
        repo_course = version.course if isinstance(version, CourseSection) else version
        return repo_course in self.owned

    def whole_courses(self) -> list:
        """ Return the rows of the course that the user may see without a section, as the last pull
        of their repos left it, with its drafts: the ones of their repos first. The repos that do
        not have it anymore (hidden) only show it in its sections """
        others = [repo_course for repo_course in self.courses if repo_course not in self.owned]
        return [repo_course for repo_course in self.owned + (others if has_role('admin') else [])
            if not repo_course.hidden]

    def whole_choices(self) -> list:
        """ Return whole_courses() for the buttons that choose one of them, as (row, name of its
        repo), with the owner of the repos of others. A single one needs no name: it is the course,
        and its name is empty """
        whole_courses = self.whole_courses()
        if len(whole_courses) < 2:
            return [(repo_course, '') for repo_course in whole_courses]
        return [(repo_course, repo_course.repo.folder if repo_course in self.owned
            else f'{repo_course.repo.user.username}/{repo_course.repo.folder}')
            for repo_course in whole_courses]

    def sections(self) -> list:
        """ Return the sections of the course whose version the user may choose: the ones that show
        their repos, and the ones that they teach, or all of them for the administrators """
        if not self.owned and not has_role('admin'):
            return self.taught
        return [section for section in course_sections(self.name)
            if has_role('admin') or self.owns(section) or section in self.taught]

    def find_section(self, section_id: int) -> CourseSection | None:
        """ Return the one of sections() of the given id, or None """
        return next((section for section in self.sections() if section.id == section_id), None)

    def find_repo(self, repo_id: int) -> RepoCourse | None:
        """ Return the one of whole_courses() in the repo of the given id, or None """
        return next((repo_course for repo_course in self.whole_courses()
            if repo_course.repo_id == repo_id), None)

    def find_commit(self, commit: str) -> CourseSection | RepoCourse | None:
        """ Return one of whole_courses() or of sections() that shows the commit, any of them since
        all show the same version, or None """
        return next((version for version in self.whole_courses() + self.sections()
            if version.commit == commit), None)

    def usual_version(self) -> CourseSection | RepoCourse | None:
        """ Return the version of the course that the user sees until they choose another one: the
        last pull of the last repo of theirs that has it, or, for the administrators, of any repo.
        Without them, the one of a section that they teach, or else of the last section offered
        with their repos, which do not have the course anymore. None if they may not see it """
        whole_courses = self.whole_courses()
        if whole_courses:
            return whole_courses[0]
        if self.taught:
            return current_section(self.taught)
        return max(self.sections(), key=lambda section: section.id, default=None)

def hides_drafts(course: vyg.Course, code: str) -> bool:
    """ Return whether the logged user, whose solutions in the loaded course are in the section of
    the given code (CourseController.find_course_version()), does not see its drafts: the students
    of a section, and its professors who do not own the repo of that version. In the review of a
    student, the code is the one of their section, where they do not see them """
    return code != NO_SECTION_CODE or not (has_role('admin') or owns_version(course))

def owns_version(course: vyg.Course) -> bool:
    """ Return whether the loaded course is in a repo of the logged user, who may fix its files """
    user_id = User.logged_id()
    repo_course = RepoCourse.of_version(course) if user_id else None
    return bool(repo_course and repo_course.owned_by(user_id))
