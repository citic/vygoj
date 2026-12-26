""" What the users may do now with the problems and pages of a course, by the dates of their section
(CourseDates of courses/material_dates.py, #214), and the ones that its professor set for each
student (courses/student_dates.py, #234): the students of a section open them from their start, and
solve them until their deadline, and then they only read them, or nothing if their overdue_policy is
hidden. From the archive date of the section, they only read what is open, also with an extension
(#96). The dates do not stop the professor of the course, administrators, nor the review of a
student. The server decides with the moment when each request arrived, whatever the page shows. See
"Dates of the contents" in design/readme.adoc """
import datetime
import typing

import flask
from flask_babel import force_locale, gettext

import vyg
from activity_log import log_event
from courses.course_contents import list_materials
from courses.course_controller import shown_version, shown_view
from courses.course_section import NO_SECTION_CODE, CourseSection
from courses.material_dates import ShownDates
from courses.student_dates import dates_for
from users import User

class Attempt(typing.NamedTuple):
    """ Something that a user sent to solve a problem or a page, which its dates may reject """
    # run, save, or answer. A rejected one is a run_rejected, save_rejected, or answer_rejected
    # event of the activity log
    action: str
    # When its request arrived: what arrives before the deadline is on time, though it ends later
    arrived: datetime.datetime
    # Fields for the data of its event, already checked and bounded
    data: dict
    # The code of the section that the page of the request shows, as the browser sent it, or None if
    # it sent none (check_section())
    section_code: str | None = None

class MaterialAccess:
    """ What the logged user may do with a problem or page of a course """

    def __init__(self, material: vyg.Material, section: CourseSection | None, section_code: str,
            now: datetime.datetime = None, student_id: int = None):
        """ The access to the material at the moment now (this one by default) of the logged user,
        who sees the version of its course of the section (None for the last pull), and whose
        solutions are in the section of the given code (shown_version()).
        The professor who reviews a student sees the dates of the one of the given id """
        self.material = material
        self.section_code = section_code
        # Whether the dates stop the user: only the students of a section
        self.bound = section is not None and section_code != NO_SECTION_CODE
        if self.bound:
            student_id = User.logged_id()
        self.dates = dates_for(material.get_course(), section, student_id, now)
        # The section if it is archived for the user, or None. The dates have the moment now
        self.archived = section if self.bound and section.is_archived(self.dates.now) else None

    @staticmethod
    def of_user(material: vyg.Material, review=None) -> 'MaterialAccess':
        """ Return the access of the logged user to the material, or of the professor who sees it in
        the review of a student (StudentReview) """
        if review:
            return MaterialAccess(material, review.section, NO_SECTION_CODE,
                student_id=review.student.id)
        _, section, code = shown_view(material.get_course().name)
        return MaterialAccess(material, section, code)

    def shown_dates(self) -> ShownDates | None:
        """ Return the dates of the material for its page, the ones of the student or of the
        section, or None without dates or section """
        return None if self.dates.planned else self.dates.shown(self.material)

    def page_view(self) -> dict:
        """ Return what the page of the material takes from its access in its it """
        return {
            # When the material opens and closes for the students of the section, or None
            'dates': self.shown_dates(),
            # Whether its deadline stops the user, now or later, and whether they only read it: a
            # problem and their solution, which they do not change, save, nor run, or a page,
            # whose questions take no more answers
            'closes': self.closes(),
            'read_only': self.read_only(),
            # The section if it is archived, so they only read it too, or None
            'archived': self.archived,
        }

    def closes(self) -> bool:
        """ True if the deadline of the material stops the user, now or later, so its page tells
        them when it happens """
        return self.bound and self.dates.moments(self.material).finish is not None

    def access(self) -> str:
        """ Return what the user may do with the material now, as CourseDates.access(): an archived
        section opens nothing, and what its students could still solve, they only read """
        access = self.dates.access(self.material) if self.bound else 'solve'
        return 'read' if access == 'solve' and self.archived else access

    def read_only(self) -> bool:
        """ True if the user may read the material, but not solve it anymore """
        return self.access() == 'read'

    def unopened(self) -> frozenset:
        """ Return the names of the problems and pages of the course that the user may not open now,
        which the links to the materials before and after another one leave out """
        if not self.bound:
            return frozenset()
        return frozenset(material.name for _, material
            in list_materials(self.material.get_course().contents)
            if self.dates.access(material) == 'none')

    def check(self, attempt: Attempt = None):
        """ Stop the request with 403 if the user may not open the material now, or may not solve it
        with the given attempt, which is logged. The page of a material that does not open tells
        its dates, and the scripts get a JSON error, as in other errors """
        access = self.access()
        if access == 'solve' or access == 'read' and not attempt:
            return
        obstacle = self.obstacle(access)
        if attempt:
            self.log_rejection(attempt, obstacle)
        if flask.request.is_json or flask.request.accept_mimetypes.best == 'application/json':
            flask.abort(flask.make_response({ 'error': rejection_reason(obstacle) }, 403))
        if access == 'read':
            # A form of a page without scripts goes back to it, which tells that it is closed
            flask.flash(rejection_reason(obstacle), 'warning')
            flask.abort(flask.redirect(self.material.build_url(), 303))
        course = self.material.get_course()
        flask.abort(flask.make_response(flask.render_template('not_open.html', it={
            'user': flask.session.get('user'),
            'breadcrumbs': [{ 'href': course.build_url(), 'text': course.name }],
            'title': self.material.title or self.material.name,
            'course': course,
            'reason': rejection_reason(obstacle),
            'dates': self.shown_dates(),
        }), 403))

    def obstacle(self, access: str) -> str:
        """ Return what stops the user, whose access to the material is not 'solve': its section is
        'archived', or the material is 'closed' or 'waiting'. The archived section goes first in
        what they may read, since another deadline would not let them solve it, but it is not why
        the material does not open """
        if access == 'read' and self.archived:
            return 'archived'
        return self.dates.state(self.dates.moments(self.material))

    def log_rejection(self, attempt: Attempt, obstacle: str):
        """ Log the attempt that the obstacle rejected, with the reason in English, whatever the
        language of the user, and the date, so the professor may check a claim """
        with force_locale('en'):
            reason = rejection_reason(obstacle)
        log_event(f'{attempt.action}_rejected', { **attempt.data, 'reason': reason,
            **self.obstacle_date(obstacle) }, attempt.arrived,
            course=self.material.get_course().name, section_code=self.section_code,
            material=self.material.name, type=self.material.type)

    def obstacle_date(self, obstacle: str) -> dict:
        """ Return the date of the obstacle for the log, as {field: date in ISO 8601} """
        if obstacle == 'archived':
            return { 'archive_date': self.archived.archive_date.isoformat() }
        dates = self.dates.moments(self.material)
        if obstacle == 'closed':
            return { 'deadline': dates.last_minute.isoformat() }
        return { 'start': dates.start.isoformat() }

def enter_course(name: str, attempt: Attempt = None, find_version=shown_version) -> tuple:
    """ Return the course of the given name in the version that the logged user sees, its section,
    and the code of the section of their solutions, as shown_version(), for one of its materials,
    or abort with 404 if they may not see it. The media files of the materials find their version
    in another way (find_version, file_version()). An attempt from the page of another section is
    stopped (check_section()) """
    course, section, section_code = find_version(name)
    if not course:
        flask.abort(404)
    if attempt:
        check_section(attempt, section_code, name)
    return course, section, section_code

def check_section(attempt: Attempt, section_code: str, course_name: str):
    """ Stop the request with 409 if the page that sent the attempt shows a section other than the
    one of the given code, which the logged user sees now: they entered it in another tab (#244), so
    their work would go to a section that they are not looking at. A form without scripts goes to
    the page of the course, which tells it """
    if attempt.section_code in (None, section_code):
        return
    error = gettext('You entered another section of this course in another tab. Reload the page '
        'to continue in that section.')
    if flask.request.is_json or flask.request.accept_mimetypes.best == 'application/json':
        flask.abort(flask.make_response({ 'error': error }, 409))
    flask.flash(error, 'warning')
    flask.abort(flask.redirect(flask.url_for('get_course', name=course_name), 303))

def rejection_reason(obstacle: str) -> str:
    """ Return why a user is stopped (MaterialAccess.obstacle()): their section is archived, or the
    material closed, or it has not opened yet """
    if obstacle == 'archived':
        return gettext('The section is archived.')
    return (gettext('The deadline has passed.') if obstacle == 'closed'
        else gettext('It has not opened yet.'))
