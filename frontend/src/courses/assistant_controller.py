""" The assistants of a section (courses/section_assistant.py) in the Settings tab of its page,
where its professor adds and removes them """
import flask
from flask_babel import gettext

from activity_log import log_event
from courses.course_section import CourseSection, section_code
from courses.section_assistant import MAX_ASSISTANTS, SectionAssistant, section_copy
from courses.section_controller import SectionController
from db import commit_unique, db, is_id
from users import MAX_USERNAME_LENGTH, User

def find_user(name: str) -> User | None:
    """ Return the active user of the given username, or else of the given email, or None """
    if not name or len(name) > MAX_USERNAME_LENGTH or '\0' in name:
        return None
    active = db.select(User).filter_by(status='active')
    return (db.session.scalar(active.where(User.username == name))
        or db.session.scalar(active.where(db.func.lower(User.email) == name.lower()).limit(1)))

def log_assistant(section: CourseSection, action: str, user_id: int):
    """ Log that the professor added or removed (action) the user as an assistant """
    log_event('section_assistant', { 'section_id': section.id, 'action': action,
        'assistant_user_id': user_id }, course=section.course.name,
        section_code=section_code(section))

class AssistantController:
    """ Adds and removes the assistants of a section of the logged professor """

    @staticmethod
    def add(section_id: int):
        """ Make the user of the username or email of the form an assistant of the section """
        section = SectionController.own_section(section_id)
        user = find_user(flask.request.form.get('user', '').strip())
        assistants = SectionAssistant.of_section(section.id)
        if not user:
            flask.flash(gettext('No active user has this username or email.'), 'error')
        elif section.is_taught_by(user.id):
            flask.flash(gettext('%(name)s is a professor of the section.',
                name=user.fullname or user.username), 'error')
        elif any(assistant.user_id == user.id for assistant in assistants):
            flask.flash(gettext('%(name)s is already an assistant of the section.',
                name=user.fullname or user.username), 'info')
        elif len(assistants) >= MAX_ASSISTANTS:
            flask.flash(gettext('A section has at most %(count)d assistants.',
                count=MAX_ASSISTANTS), 'error')
        else:
            db.session.add(SectionAssistant(section_id=section.id, user_id=user.id,
                **section_copy(section)))
            if commit_unique():
                log_assistant(section, 'add', user.id)
                flask.flash(gettext('%(name)s is an assistant of the section.',
                    name=user.fullname or user.username), 'success')
        return AssistantController.back(section)

    @staticmethod
    def remove(section_id: int, assistant_id: int):
        """ Remove the assistant of the given id (SectionAssistant) of the section, also from
        their résumé, e.g. one added by mistake """
        section = SectionController.own_section(section_id)
        assistant = (db.session.get(SectionAssistant, assistant_id) if is_id(assistant_id)
            else None)
        if not assistant or assistant.section_id != section.id:
            flask.abort(404)
        user = assistant.user
        db.session.delete(assistant)
        db.session.commit()
        log_assistant(section, 'remove', user.id)
        flask.flash(gettext('%(name)s is not an assistant of the section anymore.',
            name=user.fullname or user.username), 'success')
        return AssistantController.back(section)

    @staticmethod
    def back(section: CourseSection):
        """ Go back to the assistants in the page of the section """
        return flask.redirect(flask.url_for('get_section', section_id=section.id,
            _anchor='assistants'))
