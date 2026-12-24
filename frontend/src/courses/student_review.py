""" The review of a student of a section by its professor, from the table of the progress of the
section: the problem page with the solution of the student and its versions, which the professor
edits and runs without saving anything, and the page of a course with the answers of the student,
read only, with the answer keys behind a button. The professor goes through the materials of the
course with the links at the end of each one, and back to the page of the section. Both show the
version of the course of the section, as the student sees it. See "Review of a student" in
design/readme.adoc """
import functools

import flask
from flask import current_app as app
from flask_babel import gettext

import vyg
from activity_log import log_event
from courses.course_controller import CourseController
from courses.course_section import CourseSection, section_code
from courses.section_controller import SectionController
from courses.student_dates import StudentDates
from pages.page_controller import PageController
from pages.page_loader import PageLoader
from problems.problem_controller import ProblemController, load_problem, user_tests
from repos.git_repo import GitError
from repos.student_repo import StudentRepo
from users import Progress, User

class StudentReview:
    """ A student of a section whose materials its professor reviews, in the version of the course
    that the section shows """

    def __init__(self, section: CourseSection, student: User, course: vyg.Course):
        """ Review the given student of the given section, in the given version of its course """
        self.section = section
        self.student = student
        self.course = course
        # The code of the section, which names the branches of the solutions of the student and
        # keeps their grades and answers
        self.section_code = section_code(section)

    @staticmethod
    def find(section_id: int, user_id: int) -> 'StudentReview':
        """ Return the review of the user of the given id in the section of the given id, or stop
        the request: 403 if the logged user is not the professor of its course, or 404 if the
        section or the user does not exist, the user is not enrolled in the section, or the
        version of the course of the section cannot be loaded """
        section = SectionController.own_section(section_id)
        student = User.find(user_id)
        enrolled = student and CourseSection.of_student(section.course.id, student.id)
        if not enrolled or enrolled.id != section.id:
            flask.abort(404)
        course = CourseController.load_course(section.course, section)
        if course is None:
            flask.abort(404)
        return StudentReview(section, student, course)

    def material(self, name: str, kind: type) -> vyg.Material:
        """ Return the material of the given name and kind (vyg.Problem or vyg.Page) of the course,
        or stop the request with 404 """
        material = self.course.find_symbol(name)
        if not isinstance(material, kind):
            flask.abort(404)
        return material

    def load_problem(self, name: str) -> tuple:
        """ Return the problem of the given name with its files loaded, and the code of the
        section, as fetch_problem_version() of problem_controller.py, or stop the request with 404,
        also for a draft, which the student does not see, or with 503 if git fails """
        problem = self.material(name, vyg.Problem)
        return load_problem(problem, self.section_code), self.section_code

    def load_page(self, name: str) -> tuple:
        """ Return the page of the given name with its file loaded, and the code of the section, as
        fetch_page() of page_controller.py, or stop the request with 404, or with 503 if git
        fails """
        page = self.material(name, vyg.Page)
        try:
            return PageLoader.load(page), self.section_code
        except GitError:
            app.logger.exception('could not load the page %s of %s', name, self.course.name)
            flask.abort(503)

    def url(self, material: vyg.Material) -> str:
        """ Return the URL of the review of the problem or page for this student """
        return flask.url_for(f'get_review_{material.type}', section_id=self.section.id,
            user_id=self.student.id, name=material.name)

    def page_url(self) -> str:
        """ Return the URL of the page of the student (section_student.py) """
        return flask.url_for('get_section_student', section_id=self.section.id,
            user_id=self.student.id)

    def deadline_url(self) -> str:
        """ Return the URL that changes the deadlines of the student (deadline_controller.py) """
        return flask.url_for('save_student_deadline', section_id=self.section.id,
            user_id=self.student.id)

    def dates(self) -> StudentDates:
        """ Return the dates of the contents of the course for the student, now """
        return StudentDates.of_student(self.course, self.section, self.student.id)

    def back_url(self) -> str:
        """ Return the URL of the page of the section in the tab of its exercises, where the review
        started. The script of the page of the student changes the tab (student-tabs.js) """
        return flask.url_for('get_section', section_id=self.section.id, _anchor='exercises')

    @functools.cached_property
    def grades(self) -> dict:
        """ The grades of the student in the problems and pages of the course, as {name: grade} """
        return Progress.of_users(self.course.name, self.section_code,
            [self.student.id]).get(self.student.id, {})

    def breadcrumbs(self, material: vyg.Material) -> list:
        """ Return the breadcrumbs of the review of the material: the course, which the home page
        lists, the section, and the material """
        return [
            { 'href': flask.url_for('get_index', _anchor='taught_courses'),
                'text': self.course.name },
            { 'href': self.back_url(), 'text': self.section_code },
            { 'href': self.url(material), 'text': material.name },
        ]

    def student_name(self) -> str:
        """ Return the name of the student that the pages show: their full name, or else their
        username """
        return self.student.fullname or self.student.username

    def section_name(self) -> str:
        """ Return the name of the section that the pages show, e.g. Section 001 """
        return gettext('Section %(number)s', number=self.section.padded_number())

    def last_language(self, problem: vyg.Problem) -> str | None:
        """ Return the language of the last version of the solution of the student to the problem,
        which its page starts with, or None if they have none, or git failed """
        try:
            return StudentRepo(self.student.username).last_language(self.course.name,
                self.section_code, problem.name, problem.languages)
        except (GitError, OSError, ValueError):
            app.logger.exception('could not find the language of %s/%s', self.course.name,
                problem.name)
            return None

    def log_visit(self, name: str, kind: type):
        """ Log the visit of the professor to the review of the material of the given name and kind
        (vyg.Problem or vyg.Page), with the id of the student (review_user_id), or stop the request
        with 404 if the course has no such material """
        material = self.material(name, kind)
        log_event('visit', { 'review_user_id': self.student.id }, course=self.course.name,
            section_code=self.section_code, material=material.name, type=material.type)

class ReviewController:
    """ The routes of the review of a student of a section by its professor (main.py), which check
    that the logged user may review them (StudentReview.find()), and then show the problems and
    pages as ProblemController and PageController do, with the solutions and answers of the
    student """

    @staticmethod
    def get_problem(section_id: int, user_id: int, name: str):
        """ Show the problem page with the solution of the student """
        review = StudentReview.find(section_id, user_id)
        review.log_visit(name, vyg.Problem)
        return ProblemController.get_problem(review.course.name, name, review)

    @staticmethod
    def post_problem(section_id: int, user_id: int, name: str):
        """ Answer an action of the problem page of the review: fetch the problem, get a key of the
        language server, or run the solution, which saves nothing """
        review = StudentReview.find(section_id, user_id)
        return ProblemController.post_problem(review.course.name, name, review)

    @staticmethod
    def get_versions(section_id: int, user_id: int, name: str):
        """ Answer the versions of the solution of the student to the problem """
        review = StudentReview.find(section_id, user_id)
        return ProblemController.get_versions(review.course.name, name, review)

    @staticmethod
    def get_version(section_id: int, user_id: int, name: str, commit: str):
        """ Answer the files of a version of the solution of the student to the problem """
        review = StudentReview.find(section_id, user_id)
        return ProblemController.get_version(review.course.name, name, commit, review)

    @staticmethod
    def get_tests(section_id: int, user_id: int, name: str):
        """ Answer the test cases that the student wrote for the problem """
        review = StudentReview.find(section_id, user_id)
        return user_tests(review.course.name, name, review)

    @staticmethod
    def get_page(section_id: int, user_id: int, name: str):
        """ Show the page with the answers of the student, read only """
        review = StudentReview.find(section_id, user_id)
        review.log_visit(name, vyg.Page)
        return PageController.get_page(review.course.name, name, review)
