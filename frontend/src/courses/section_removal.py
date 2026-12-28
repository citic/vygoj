""" The end of a section before its time (#97): the page where its professor, an administrator, or
who heads a unit that offers it deletes the section, if none of its students has work of their own
in it (courses/section_work.py), or archives it since today instead, so its students only read it
(#96). A section with work is not deleted by anybody for now. Only its professor sees what each
student did; the others see only the totals. See "Closing a section" in design/readme.adoc """
import flask
from flask_babel import gettext

from activity_log import log_event
from courses.course_section import CourseSection, section_code
from courses.rubric import remove_unused_items
from courses.scheme_tree import remove_unused
from courses.section_calendar import today
from courses.section_controller import SectionController, edit_changes
from courses.section_work import SectionWork, delete_work
from db import db
from units.academic_unit import AcademicUnit
from units.unit_access import UnitAccess
from users import User, has_role

class SectionRemovalController:
    """ Deletes and archives sections, after a page that tells what each one means """

    @staticmethod
    def show(section_id: int):
        """ Show the page that asks whether to delete the section or to archive it, with the work
        of its students, one by one only for its professor """
        section, teaches = SectionRemovalController.find_section(section_id)
        work = SectionWork(section)
        unit = SectionRemovalController.origin_unit(section)
        back_url = SectionRemovalController.back_url(unit)
        return flask.render_template('section_delete.html', it={
            'title': gettext('Delete section %(number)s of %(name)s',
                number=section.padded_number(), name=section.course.name),
            'user': flask.session.get('user'),
            'section': section,
            'section_code': section_code(section),
            'work': work,
            'students': work.students() if teaches else None,
            # The unit whose sections the user was seeing, where the forms go back
            'unit': unit,
            'back_url': back_url,
            'breadcrumbs': [{ 'href': back_url,
                'text': unit.short_name() if unit else section.course.name }],
        })

    @staticmethod
    def delete(section_id: int):
        """ Delete the section with its enrollments, its invitations, and what is stored by its
        code, unless a student has work of their own in it, also if they did it after the page was
        shown. The solutions stay in the repos of the students """
        section, _ = SectionRemovalController.find_section(section_id, change=True)
        # Who enrolls meanwhile waits for it, and then finds no section
        CourseSection.lock(section.id)
        unit = SectionRemovalController.origin_unit(section)
        back_url = SectionRemovalController.back_url(unit)
        repo_course, commit, code = section.course, section.commit, section_code(section)
        name, number, work = repo_course.name, section.padded_number(), SectionWork(section)
        if not work.is_empty():
            db.session.rollback()
            flask.flash(gettext('Section %(number)s of %(name)s was not deleted, because its'
                ' students have work in it. Archive it instead.', number=number, name=name),
                'error')
            return flask.redirect(flask.url_for('get_section_removal', section_id=section_id,
                unit=unit and unit.id))
        data = { 'section_id': section.id, **section.values(), 'commit': commit,
            'students': work.enrolled, 'invitations': work.invited }
        # The offer of a unit keeps the section, for another professor, or the same one, to open it
        offered = section.replace_in_offer() if section.offer_id is not None else None
        delete_work(section)
        course_id = section.course_id
        db.session.execute(db.delete(CourseSection).filter_by(id=section.id))
        # The database left the schemes, rubrics, and scales of the section without owner
        db.session.expire_all()
        remove_unused(course_id, None)
        remove_unused_items(course_id, None)
        db.session.commit()
        SectionController.release(repo_course, commit)
        if offered is not None:
            data.update(offer_id=offered.offer_id, offered_section_id=offered.id)
        log_event('section_delete', data, course=name, section_code=code)
        flask.flash(gettext('Section %(number)s of %(name)s deleted.', number=number, name=name),
            'success')
        return flask.redirect(back_url)

    @staticmethod
    def archive(section_id: int):
        """ Archive the section since today, whatever its archive date was. Its other dates stay,
        since the ones of its contents depend on them, so its professor opens it again by changing
        only the archive date """
        section, _ = SectionRemovalController.find_section(section_id, change=True)
        back_url = SectionRemovalController.back_url(
            SectionRemovalController.origin_unit(section))
        name, number = section.course.name, section.padded_number()
        if section.is_archived():
            db.session.rollback()
            flask.flash(gettext('Section %(number)s of %(name)s was already archived.',
                number=number, name=name), 'info')
            return flask.redirect(back_url)
        old_values = section.values()
        section.archive_date = today()
        db.session.commit()
        log_event('section_edit', { 'section_id': section.id,
            'changes': edit_changes(old_values, section.password, section) }, course=name,
            section_code=section_code(section))
        flask.flash(gettext('Section %(number)s of %(name)s archived: its students can only read'
            ' it.', number=number, name=name), 'success')
        return flask.redirect(back_url)

    @staticmethod
    def find_section(section_id: int, change: bool = False) -> tuple:
        """ Return the section of the given id, and whether the logged user is its professor. Stop
        the request with 404 if it does not exist, or with 403 if the user is not its professor, an
        administrator, nor heads a unit that offers it or one that contains it, which are locked
        if the request changes the section, so nobody changes it after losing the unit """
        section, user_id = CourseSection.find(section_id), User.logged_id()
        if section is None or not user_id:
            flask.abort(404)
        if has_role('professor') and section.course.owned_by(user_id):
            return section, True
        access = UnitAccess.for_change() if change else UnitAccess()
        access.require(access.is_admin or any(map(access.may_add, section.offering_units())))
        return section, False

    @staticmethod
    def origin_unit(section: CourseSection) -> AcademicUnit | None:
        """ Return the unit whose sections the user was seeing (?unit=<id>), one of the ones that
        offer the section, or None """
        unit_id = flask.request.args.get('unit', type=int)
        return next((unit for unit in section.offering_units() if unit.id == unit_id), None)

    @staticmethod
    def back_url(unit: AcademicUnit | None) -> str:
        """ Return where the user goes after deleting or archiving the section, or if they cancel:
        the sections of the unit, or else the courses that they teach """
        if unit is not None:
            return flask.url_for('get_unit_sections', unit_id=unit.id)
        return flask.url_for('get_index', _anchor='taught_courses')
