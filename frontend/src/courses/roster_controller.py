""" The students of a section (courses/section_roster.py) in the Students tab of its page, where its
professor adds and withdraws them, and opens their signature sheets (courses/signature_sheet.py) """
import flask
from flask_babel import gettext

from courses.class_list import MAX_STUDENTS, ClassListError, read_class_list
from courses.course_controller import CourseController
from courses.course_section import CourseSection, Enrollment, section_code
from courses.section_controller import NO_STORE, SectionController
from courses.section_invitation import SectionInvitation, log_student
from courses.section_roster import RosterChange, SectionRoster
from courses.signature_sheet import SignatureForm, signature_header, signature_rows
from db import db, is_id
from table_file import read_table_file
from users import User

# Encodings of the lists: UTF-8, or else the one of the CSV files of Excel in Windows
ENCODINGS = ('utf-8-sig', 'cp1252')
# Longest text of the list that the professor writes or pastes, in characters. A file may be longer
MAX_TEXT_LENGTH = 100_000

class RosterController:
    """ Adds and withdraws the students of a section of the logged professor, and shows their
    signature sheets """

    @staticmethod
    def add(section_id: int):
        """ Enroll or invite the students of the file and of the text of the form, and show the tab
        with what happened with each one. Only in the sections with manual enrollment """
        section = SectionController.own_section(section_id)
        if not section.manual_enroll:
            flask.abort(403)
        text = flask.request.form.get('emails', '')
        try:
            students = RosterController.read_students(flask.request.files.get('list'), text)
        except ValueError:
            flask.flash(gettext('The list must be a CSV or TSV file of up to 1 MiB, or a text, with'
                ' up to %(count)d students. Save the workbooks of a spreadsheet as CSV.',
                count=MAX_STUDENTS), 'error')
            return RosterController.show(section, text=text)
        if not students:
            flask.flash(gettext('The list has no students: choose a file, or write their emails.'),
                'error')
            return RosterController.show(section, text=text)
        return RosterController.show(section, report=RosterChange(section, students).apply())

    @staticmethod
    def read_students(file, text: str) -> list:
        """ Return the students of the file, if any, and of the text. Raise ValueError if one of
        them cannot be read, or if they have too many students """
        if len(text) > MAX_TEXT_LENGTH:
            raise ClassListError
        # Browsers send a file without name when the user does not choose one
        students = (read_class_list(read_table_file(file, ENCODINGS)) if file and file.filename
            else [])
        students += read_class_list(text)
        if len(students) > MAX_STUDENTS:
            raise ClassListError
        return students

    @staticmethod
    def show(section: CourseSection, **shown):
        """ Show the Students tab of the page of the section, with a report or a text
        (SectionRoster) """
        return SectionController.render(SectionController.section_form(section, sent=False),
            section, tab='students', roster=SectionRoster(section, **shown))

    @staticmethod
    def show_signatures(section_id: int):
        """ Show a signature sheet of the section, with the fields of its form in the URL
        (SignatureForm), to print it. The page of the section checks them before, so a URL with
        others gets 400 """
        section = SectionController.own_section(section_id)
        form = SignatureForm(formdata=flask.request.args)
        if not form.validate():
            flask.abort(400)
        repo_course = section.course
        return flask.render_template('signature_sheet.html', it={
            # Browsers suggest it as the name of the PDF file
            'title': (gettext('Signatures of %(name)s', name=repo_course.name) if form.generic.data
                else gettext('Signatures of section %(number)s of %(name)s',
                    number=section.padded_number(), name=repo_course.name)),
            'user': flask.session.get('user'),
            # The version of the course of the section, None if it cannot be loaded
            'course': CourseController.load_course(repo_course, section),
            'course_name': repo_course.name,
            'header': signature_header(section, form),
            'generic': form.generic.data,
            'rows': signature_rows(SectionRoster(section).rows, form),
            'breadcrumbs': [
                { 'href': flask.url_for('get_index', _anchor='taught_courses'),
                    'text': repo_course.name },
                { 'href': flask.url_for('get_section', section_id=section.id, _anchor='students'),
                    'text': section_code(section) }],
        }), 200, NO_STORE

    @staticmethod
    def withdraw(section_id: int, user_id: int):
        """ Withdraw the student from the section, also one who enrolled by themselves. Their grades
        and solutions stay, by the code of the section, so they get them back if they enroll in it
        again, and the tab shows them as withdrawn """
        section = SectionController.own_section(section_id)
        user = User.find(user_id)
        enrollment = user and Enrollment.find(section, user.id)
        if not enrollment:
            flask.abort(404)
        enrollment.withdraw(by_themselves=False)
        db.session.commit()
        log_student(section, 'withdraw', student_user_id=user.id)
        flask.flash(gettext('%(name)s is not a student of the section anymore.',
            name=user.fullname or user.username), 'success')
        return RosterController.back(section)

    @staticmethod
    def withdraw_invitation(section_id: int, invitation_id: int):
        """ Delete a pending invitation to the section, e.g. one with a mistyped email """
        section = SectionController.own_section(section_id)
        invitation = (db.session.get(SectionInvitation, invitation_id) if is_id(invitation_id)
            else None)
        if not invitation or invitation.section_id != section.id:
            flask.abort(404)
        email = invitation.email
        SectionInvitation.remove(section.id, [email])
        db.session.commit()
        log_student(section, 'withdraw', invitation_id=invitation_id)
        flask.flash(gettext('The invitation of %(email)s was withdrawn.', email=email), 'success')
        return RosterController.back(section)

    @staticmethod
    def back(section: CourseSection):
        """ Go back to the students in the page of the section """
        return flask.redirect(flask.url_for('get_section', section_id=section.id,
            _anchor='students'))
