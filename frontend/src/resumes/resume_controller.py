""" The pages of the résumé of a user (resumes/resume.py): the Résumé tab of their preferences,
where they write it and choose with whom they share it, the page where they read and print it, the
one for the users of VygOJ with whom they share it, and its public page, which anyone with the link
opens, without a session """
import flask
from flask_babel import gettext

from activity_log import log_event
from avatars import avatar_url, send_avatar
from courses.section_assistant import SectionAssistant
from db import db
from profiles.student_profile import profile_breadcrumbs
from profiles.user_access import UserAccess
from resumes.course_records import assistantships
from resumes.resume import SHOWN_COLUMNS, Resume, changed_fields, new_guid
from resumes.resume_form import LinkForm, ResumeForm
from resumes.resume_view import period_text, resume_view
from sso import site_url_for
from users import User, UserForm, is_admin, require_login

# Headers of the public pages: search engines do not list them, and nothing keeps them, so they
# are gone when their user disables the link
PUBLIC_HEADERS = { 'X-Robots-Tag': 'noindex, nofollow, noarchive', 'Cache-Control': 'no-store' }
# The ones of the page for the users of VygOJ, which nothing keeps after its user stops sharing it
SHARED_HEADERS = { 'Cache-Control': 'no-store' }

class ResumeController:
    """ Shows and saves the résumé of the logged user, and shows the public ones """

    @staticmethod
    def tab(form: ResumeForm = None) -> dict:
        """ Return the data of the Résumé tab of the preferences (templates/user.html): the form
        with the stored résumé of the logged user, or the given one, which has errors, and its
        public link. The latter form selects the tab, whose changes are not saved yet """
        resume = Resume.of_user(User.logged_id())
        assisted = assistantships(resume.user_id)
        return {
            'form': form or ResumeForm.of_resume(resume,
                [assistant.id for assistant, _ in assisted if assistant.shown]),
            'selected': form is not None,
            # The sections where the user was an assistant, read only, by the ids of their boxes
            'assistantships': { assistant.id: { **entry, 'period': period_text(entry) }
                for assistant, entry in assisted },
            'page_url': flask.url_for('get_user_page', user_id=resume.user_id),
            'link': ResumeController.link(resume),
            'hidden': resume.hidden,
        }

    @staticmethod
    def link(resume: Resume) -> str | None:
        """ Return the public link of the résumé, or None without it """
        return resume.public_guid and site_url_for('get_public_resume',
            public_guid=resume.public_guid)

    @staticmethod
    def show():
        """ Show the résumé of the logged user to them, with what VygOJ adds to it """
        require_login()
        user = User.find(User.logged_id())
        return flask.render_template('resume.html', it={
            'title': user.fullname or user.username,
            'user': flask.session['user'],
            'resume': resume_view(user.id, Resume.of_user(user.id).content),
            'photo_url': avatar_url(user.avatar_guid, 'large'),
            'editable': True,
        })

    @staticmethod
    def save():
        """ Save the résumé that the logged user wrote and with whom they share it, and go back to
        its tab, or show it again with the errors of its fields """
        require_login()
        form = ResumeForm()
        if not form.validate_on_submit():
            flask.flash(gettext('The résumé was not saved: correct its fields in red.'), 'error')
            return UserForm.show_preferences(ResumeController.tab(form))
        user_id = User.logged_id()
        resume, content, sharing = Resume.of_user(user_id), form.content(), form.sharing()
        fields = changed_fields(resume.content, content)
        shares = sharing != resume.sharing()
        if fields:
            Resume.store(user_id, content)
        if shares:
            Resume.store_sharing(user_id, **sharing)
        if ResumeController.show_assistantships(user_id, form.assistantships.data or []):
            fields.append('assistantships')
        db.session.commit()
        if fields:
            # The log tells what changed, never what the user wrote, which is personal data
            log_event('resume_edit', { 'fields': fields })
        if shares:
            ResumeController.log_sharing('save', sharing)
        flask.flash(gettext('Résumé saved.'), 'success')
        return flask.redirect(flask.url_for('user', _anchor='resume'))

    @staticmethod
    def show_assistantships(user_id: int, shown: list) -> bool:
        """ Show in the résumé of the user only the assistantships of the given ids, in the
        transaction of the request, and return whether some of them changed """
        changed = [assistant for assistant in SectionAssistant.of_user(user_id)
            if assistant.shown != (assistant.id in shown)]
        for assistant in changed:
            assistant.shown = not assistant.shown
        return bool(changed)

    @staticmethod
    def change_link():
        """ Make, change, or disable the public link of the résumé of the logged user, at once, and
        go back to its tab. What the résumé shows is saved with it (save()) """
        require_login()
        form = LinkForm()
        if not form.validate_on_submit():
            flask.abort(400)
        user_id, action = User.logged_id(), form.action.data
        Resume.store_sharing(user_id, public_guid=new_guid() if action == 'change' else None)
        db.session.commit()
        ResumeController.log_sharing(action, Resume.of_user(user_id).sharing())
        flask.flash(gettext('The résumé has a new public link.') if action == 'change'
            else gettext('The public link does not work anymore.'), 'success')
        return flask.redirect(flask.url_for('user', _anchor='sharing'))

    @staticmethod
    def log_sharing(action: str, sharing: dict):
        """ Log what the user did to share their résumé, and with whom and what they share now
        (Resume.sharing()). The log never has the guid of the link, which opens the résumé """
        log_event('resume_link', { 'action': action, 'shared_with': sharing['shared_roles'],
            'shows': [name.removeprefix('shows_') for name in SHOWN_COLUMNS if sharing[name]] })

    @staticmethod
    def show_shared(user_id: int):
        """ Show the résumé of the user of the given id to the logged user, if they share it with
        them, with only what they chose, and never their phones nor address. The user sees it as the
        others do. The public link is not told, so nobody sends it to others. The section parameter
        tells the section of the Profile tab that opened it, where its breadcrumbs go back to """
        access = UserAccess.find(user_id)
        if not access.sees_resume():
            flask.abort(403)
        user, resume = access.user, access.resume
        name = user.fullname or user.username
        breadcrumbs = profile_breadcrumbs(access, flask.request.args.get('section', type=int))
        log_event('visit', { 'resume_user_id': user.id })
        return flask.render_template('resume.html', it={
            'title': name,
            'user': flask.session['user'],
            'breadcrumbs': breadcrumbs or [
                { 'href': flask.url_for('get_user_page', user_id=user.id), 'text': name }],
            'resume': resume_view(user.id, resume.shared_content(), resume.shows_record),
            'photo_url': avatar_url(user.avatar_guid, 'large') if resume.shows_avatar else None,
            'editable': access.is_own,
        }), 200, SHARED_HEADERS

    @staticmethod
    def find_public(public_guid: str) -> tuple:
        """ Return the résumé of the public link of the guid and its user, or answer 404: without
        that link, when its user is suspended, or when an administrator hid it, but for the
        administrators, who review it """
        resume = Resume.of_guid(public_guid)
        user = resume and User.find(resume.user_id)
        if not user or user.status != 'active' or (resume.hidden and not is_admin()):
            flask.abort(404)
        return resume, user

    @staticmethod
    def show_public(public_guid: str):
        """ Show the résumé of the public link of the guid to anyone, with only what its user
        chose, and never their username nor the email of their account """
        resume, user = ResumeController.find_public(public_guid)
        # The path of the log does not have the guid, which opens the résumé
        log_event('visit', { 'resume_user_id': user.id }, path='/resume')
        photo_url = (flask.url_for('get_public_photo', public_guid=public_guid)
            if resume.shows_avatar and user.avatar_guid else None)
        return flask.render_template('resume.html', it={
            'title': user.fullname or gettext('Résumé'),
            'user': flask.session.get('user'),
            'resume': resume_view(user.id, resume.public_content(), resume.shows_record),
            'photo_url': photo_url,
            'editable': False,
        }), 200, PUBLIC_HEADERS

    @staticmethod
    def get_public_photo(public_guid: str):
        """ Send the photo of the résumé of the public link of the guid, if its user shows it. Its
        URL is the one of the link, and not the one of the avatar, which only logged users open, so
        it stops working with the link """
        resume, user = ResumeController.find_public(public_guid)
        if not resume.shows_avatar or not user.avatar_guid:
            flask.abort(404)
        response = send_avatar(user.username, user.avatar_guid, 'large', max_age=0)
        response.headers.update(PUBLIC_HEADERS)
        return response
