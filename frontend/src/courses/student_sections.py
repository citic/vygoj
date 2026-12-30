""" The sections of a course where a user is enrolled, and the ones that they see (#93, #244). Most
students take a course in a section, and maybe again in a later one, so they see the last one that
started. Who takes an indefinite section and the one of a term at once chooses which one they see:
its version of the course, its dates, and their grades and solutions in it. Until they choose, they
see the one of the term, or the indefinite one once the other is archived (#96). See "Two sections
at once" in design/readme.adoc """
import flask
from flask_babel import gettext

from activity_log import log_event
from db import db
from courses.course_section import CourseSection, Enrollment, current_section, section_code
from courses.repo_course import now
from courses.section_calendar import time_zone
from users import User

class StudentSections:
    """ The sections of a course where a user is or was enrolled, at least one """

    def __init__(self, enrollments: list):
        """ Take the enrollments of the user in the sections of the course """
        self.enrollments = { enrollment.section_id: enrollment for enrollment in enrollments }
        self.sections = [enrollment.section for enrollment in enrollments]
        # The sections that the user takes at once, one or two, and the one that they see
        self.at_once = sections_at_once(self.sections)
        self.shown = self.chosen() or self.first_section()

    @staticmethod
    def of_user(user_id: int) -> list:
        """ Return the StudentSections of each course of the user, in the order of the courses """
        courses = {}
        for enrollment in Enrollment.of_user(user_id):
            courses.setdefault(enrollment.section.course_name, []).append(enrollment)
        return [StudentSections(enrollments) for enrollments in courses.values()]

    @staticmethod
    def of_course(user_id: int, name: str) -> 'StudentSections | None':
        """ Return the sections of the user in the course of the given name, whatever repo they
        show, or None if they are not enrolled """
        enrollments = Enrollment.of_user(user_id, name)
        return StudentSections(enrollments) if enrollments else None

    def first_section(self) -> CourseSection:
        """ Return the section that the user sees until they choose: the one of the term, or the
        other one that they take at once if only that one is not archived, where they may still
        solve the course """
        return next((section for section in self.at_once if not section.is_archived()),
            self.at_once[0])

    def chosen(self) -> CourseSection | None:
        """ Return the section that the user entered last of the two that they take at once, or None
        if they did not choose since they take the one of the term, which goes first: a new term
        shows its section again. Neither does the choice of a section count once it is archived,
        unless they entered it again to read it """
        term = self.at_once[0]
        enrolled_at = self.enrollments[term.id].enrolled_at
        def counts(enrollment: Enrollment) -> bool:
            entered_at, section = enrollment.entered_at, enrollment.section
            return (bool(entered_at) and entered_at >= enrolled_at and (term.start_date is None
                or entered_at.astimezone(time_zone()).date() >= term.start_date)
                and section.is_archived() == section.is_archived(entered_at))
        entered = [enrollment for enrollment in
            (self.enrollments[section.id] for section in self.at_once) if counts(enrollment)]
        last = max(entered, key=lambda enrollment: enrollment.entered_at, default=None)
        return last and last.section

    def other(self) -> CourseSection | None:
        """ Return the section that the user takes at once with the one that they see, or None """
        return next((section for section in self.at_once if section != self.shown), None)

    def next_section(self) -> CourseSection | None:
        """ Return the section where the user takes the course again once it starts, or None """
        return current_section([section for section in self.sections
            if section not in self.at_once and not section.has_started()])

    def enter(self, section: CourseSection) -> bool:
        """ Make the user see the section from now on, and commit it. Return False if it is not one
        of the sections that they take now """
        if section not in self.at_once:
            return False
        self.enrollments[section.id].entered_at = now()
        db.session.commit()
        return True

class SectionChoiceController:
    """ The buttons of a student that choose one of the two sections that they take at once, and
    that withdraw them from a section """

    @staticmethod
    def enter(section_id: int):
        """ The logged user chooses the section, whose version of the course, dates, grades, and
        solutions they see from now on """
        user_id = User.logged_id()
        section = CourseSection.find(section_id)
        student = user_id and section and StudentSections.of_course(user_id, section.course_name)
        # The same answer for the sections that do not exist, so nobody finds out which ones do
        if not student or not student.enter(section):
            flask.abort(404)
        return flask.redirect(flask.url_for('get_course', name=section.course_name))

    @staticmethod
    def leave(section_id: int):
        """ The logged user withdraws from a section where they enrolled by themselves, whenever
        they want (#97). The ones that the professor enrolled ask them, since the professor
        reflects the enrollment of the institution """
        user_id = User.logged_id()
        if not user_id:
            flask.abort(401)
        section = CourseSection.find(section_id)
        enrollment = section and Enrollment.find(section, user_id)
        # The same answer for the sections that do not exist, so nobody finds out which ones do
        if not enrollment:
            flask.abort(404)
        if not enrollment.self_enrolled:
            flask.abort(403)
        enrollment.withdraw(by_themselves=True)
        db.session.commit()
        name = section.course_name
        log_event('course_withdraw', { 'section_id': section.id }, course=name,
            section_code=section_code(section))
        flask.flash(gettext('You withdrew from %(name)s, section %(number)s.', name=name,
            number=section.padded_number()), 'success')
        return flask.redirect(flask.url_for('get_index',
            _anchor='free_courses' if section.is_free else 'enrolled_courses'))

def sections_at_once(sections: list) -> list:
    """ Return the sections that a user takes now, of the given ones of a course where they are
    enrolled: the current one (current_section()), and the last one of the other kind, indefinite or
    not, that started and overlaps with it, if any. The indefinite one goes last """
    current = current_section(sections)
    if current is None or not current.has_started():
        return [current] if current else []
    other = current_section([section for section in sections if section.has_started()
        and section.is_indefinite() != current.is_indefinite() and section.overlaps(current)])
    return sorted([current, other] if other else [current], key=CourseSection.is_indefinite)
