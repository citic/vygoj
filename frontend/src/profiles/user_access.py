""" Who sees what of a user in their page (profiles/user_page.py). The data of a user are only for
themselves, the administrators, and the professors of the sections where they are enrolled. The
name, the photo, and the courses of an active professor are for every logged user, since students
choose their courses by them. Who shares their résumé with a role shows their name to it too.
Nobody else sees the page, not even the name. See "Page of a user" in design/readme.adoc """
import functools

import flask

from courses.course_section import CourseSection
from resumes.resume import Resume
from users import User, has_role, is_admin, require_login

class UserAccess:
    """ What the logged user, who opens the page, may see of the user of the page """

    def __init__(self, user: User, viewer_id: int):
        """ The access of the logged user, whose id is viewer_id, to the page of the user """
        self.user = user
        self.viewer_id = viewer_id
        self.is_own = user.id == viewer_id

    @staticmethod
    def find(user_id: int) -> 'UserAccess':
        """ Return the access of the logged user to the page of the user of the given id, or stop
        the request: visitors go to the login, and who may not see anything of the user gets 403,
        the same answer as for an id that no user has, so nobody finds out the users by walking
        their ids. Only administrators get 404 for it """
        require_login()
        user, viewer_id = User.find(user_id), User.logged_id()
        access = user and viewer_id and UserAccess(user, viewer_id)
        if not access or not access.sees_page():
            flask.abort(404 if is_admin() and not user else 403)
        return access

    @functools.cached_property
    def shared_sections(self) -> list:
        """ The sections that the logged user teaches where the user is or was enrolled, none if the
        logged user is not a professor anymore """
        return (CourseSection.taught_by(self.viewer_id, student_id=self.user.id)
            if has_role('professor') else [])

    @functools.cached_property
    def resume(self) -> Resume:
        """ The résumé of the user, or an empty one """
        return Resume.of_user(self.user.id)

    def sees_everything(self) -> bool:
        """ True for the user of the page and for the administrators """
        return self.is_own or is_admin()

    def sees_data(self) -> bool:
        """ True if the logged user sees the username, the email, and the photo of the user, whoever
        they are: also the professors of their sections """
        return self.sees_everything() or bool(self.shared_sections)

    def sees_professor(self) -> bool:
        """ True if the user is an active professor, whom every logged user sees """
        return 'professor' in self.user.roles and self.user.status == 'active'

    def sees_resume(self) -> bool:
        """ True if the user shares their résumé with a role of the logged user, or if it is theirs.
        Administrators see it if it is shared with anybody, also the hidden ones, to review them """
        if self.is_own:
            return True
        if is_admin():
            return self.resume.is_shared()
        return (self.user.status == 'active'
            and self.resume.is_shared_with(flask.session['user'].get('roles', ())))

    def sees_photo(self) -> bool:
        """ True if the logged user sees the photo of the user, which who only sees their résumé
        does if it has the photo """
        return self.sees_data() or self.sees_professor() or self.resume.shows_avatar

    def sees_page(self) -> bool:
        """ True if the logged user sees something of the user """
        return self.sees_data() or self.sees_professor() or self.sees_resume()

    def shown_roles(self) -> list:
        """ Return the roles of the user that the page tells: every one to who sees everything, or
        else only that they are a professor. Who administers the site is nobody's business """
        return self.user.roles if self.sees_everything() else [role for role in self.user.roles
            if role == 'professor']
