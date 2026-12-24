""" The pages of the résumé of a user (resumes/resume.py): the Résumé tab of their preferences,
where they write it, and the page where they read and print it """
import flask
from flask_babel import gettext

from activity_log import log_event
from db import db
from resumes.resume import Resume, changed_fields
from resumes.resume_form import ResumeForm
from resumes.resume_view import resume_view
from users import User, UserForm, require_login

class ResumeController:
    """ Shows and saves the résumé of the logged user """

    @staticmethod
    def tab(form: ResumeForm = None) -> dict:
        """ Return the data of the Résumé tab of the preferences (templates/user.html): the form
        with the stored résumé of the logged user, or the given one, which has errors. The latter
        selects the tab, whose changes are not saved yet """
        return {
            'form': form or ResumeForm.of_content(Resume.content_of(User.logged_id())),
            'selected': form is not None,
        }

    @staticmethod
    def show():
        """ Show the résumé of the logged user to them, with what VygOJ adds to it """
        require_login()
        user = User.find(User.logged_id())
        return flask.render_template('resume.html', it={
            'title': user.fullname or user.username,
            'user': flask.session['user'],
            'resume': resume_view(user.id, Resume.content_of(user.id)),
            'avatar_guid': user.avatar_guid,
        })

    @staticmethod
    def save():
        """ Save the résumé that the logged user wrote, and go back to its tab, or show it again
        with the errors of its fields """
        require_login()
        form = ResumeForm()
        if not form.validate_on_submit():
            flask.flash(gettext('The résumé was not saved: correct its fields in red.'), 'error')
            return UserForm.show_preferences(ResumeController.tab(form))
        user_id = User.logged_id()
        content = form.content()
        fields = changed_fields(Resume.content_of(user_id), content)
        if fields:
            Resume.store(user_id, content)
            db.session.commit()
            # The log tells what changed, never what the user wrote, which is personal data
            log_event('resume_edit', { 'fields': fields })
        flask.flash(gettext('Résumé saved.'), 'success')
        return flask.redirect(flask.url_for('user', _anchor='resume'))
